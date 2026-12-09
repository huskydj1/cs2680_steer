"""Steer in the YouTube Music desktop app: a chat panel injected into the app's page, plus queue reviews on track change.
usage: python -m steer.app        (the app must be running with --remote-debugging-port=9333; see README)
The panel is the only UI. Messages go to the agent; replies come back into the panel."""
import json, threading, time, traceback
import httpx
from websockets.sync.client import connect

from .ytm import YTM, CDP, ROOT
from .agent import Steer
from .horizon import Horizon

PANEL_JS = r"""
(() => {
  if (window.__steerPanel) return;
  const css = `
  #steer-btn{position:fixed;right:18px;bottom:96px;z-index:99999;width:44px;height:44px;border-radius:22px;border:none;
    background:#fff;color:#000;font:600 18px system-ui;cursor:pointer;box-shadow:0 2px 10px rgba(0,0,0,.5)}
  #steer-panel{position:fixed;right:18px;bottom:150px;z-index:99999;width:340px;height:min(420px, calc(100vh - 200px));display:none;flex-direction:column;
    background:#181818;border:1px solid #333;border-radius:12px;box-shadow:0 6px 24px rgba(0,0,0,.6);font:13px system-ui;color:#eee}
  #steer-log{flex:1;overflow-y:auto;padding:10px;display:flex;flex-direction:column;gap:6px}
  .steer-m{padding:7px 10px;border-radius:10px;max-width:85%;white-space:pre-wrap;line-height:1.35}
  .steer-u{align-self:flex-end;background:#3a3a3a}.steer-a{align-self:flex-start;background:#262626;color:#ddd}
  .steer-n{align-self:center;color:#888;font-size:11px}
  #steer-in{border:none;border-top:1px solid #333;background:#111;color:#eee;padding:10px;font:13px system-ui;outline:none;border-radius:0 0 12px 12px}`;
  const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
  const btn = document.createElement('button'); btn.id = 'steer-btn'; btn.textContent = 'S'; btn.title = 'Steer';
  const panel = document.createElement('div'); panel.id = 'steer-panel';
  const log = document.createElement('div'); log.id = 'steer-log';
  const inp = document.createElement('input'); inp.id = 'steer-in'; inp.placeholder = 'Tell Steer what you want to hear…';
  panel.appendChild(log); panel.appendChild(inp); document.body.appendChild(panel); document.body.appendChild(btn);
  btn.onclick = () => { panel.style.display = panel.style.display === 'flex' ? 'none' : 'flex'; inp.focus(); };
  const add = (cls, text) => { const d = document.createElement('div'); d.className = 'steer-m ' + cls; d.textContent = text;
    log.appendChild(d); log.scrollTop = log.scrollHeight; return d; };
  let pending = null;
  inp.addEventListener('keydown', e => {
    e.stopPropagation();                       // keep YouTube Music's keyboard shortcuts out of the box
    if (e.key === 'Enter' && inp.value.trim()) {
      const t = inp.value.trim(); inp.value = ''; add('steer-u', t);
      pending = add('steer-a', '…'); window.steerSend(t);
    }
  });
  window.__steerReply = (text) => { if (pending) { pending.textContent = text; pending = null; } else add('steer-a', text); };
  window.__steerNote = (text) => add('steer-n', text);
  window.__steerPanel = true;
})();
"""


class AppBridge:
    def __init__(self, model="local"):
        self.y = YTM()
        self.session = {"played": [], "skipped": []}
        self.agent = Steer(self.y, self.session, ROOT / "data/notes.json", model=model, horizon=Horizon())
        self.lock = threading.Lock()          # one agent turn at a time
        self.mid = 100
        self.send_lock = threading.Lock()
        self.open()

    def open(self):
        page = next(t for t in httpx.get(CDP + "/json", timeout=5).json()
                    if t["type"] == "page" and "music.youtube.com" in t["url"])
        self.ws = connect(page["webSocketDebuggerUrl"], max_size=None)

    def cdp(self, method, params=None):
        with self.send_lock:
            self.mid += 1
            self.ws.send(json.dumps({"id": self.mid, "method": method, "params": params or {}}))

    def js(self, expr):
        self.cdp("Runtime.evaluate", {"expression": expr})

    def install(self):
        self.cdp("Runtime.enable")
        self.cdp("Page.enable")
        self.cdp("Runtime.addBinding", {"name": "steerSend"})
        self.cdp("Page.addScriptToEvaluateOnNewDocument", {"source": PANEL_JS})
        self.js(PANEL_JS)

    def reply(self, text):
        self.js(f"window.__steerReply && window.__steerReply({json.dumps(text)})")

    def note(self, text):
        self.js(f"window.__steerNote && window.__steerNote({json.dumps(text)})")

    def handle_message(self, text):
        with self.lock:
            try:
                rec = self.agent.on_message(text)
                self.reply(rec["reply"] or "Done.")
                self.note(self._summary(rec))
            except Exception as e:
                traceback.print_exc(); self.reply(f"Sorry, something went wrong ({type(e).__name__}).")

    def _summary(self, rec):
        rm = sum(len((c["args"] or {}).get("videoIds", [])) for c in rec["tool_calls"] if c["tool"] == "remove_from_queue")
        ad = sum(len((c["args"] or {}).get("videoIds", [])) for c in rec["tool_calls"] if c["tool"] == "add_to_queue")
        return f"removed {rm}, added {ad} · {rec['seconds']:.1f}s"

    def review(self, prev=None, skipped=False):
        if not self.agent.chat_log:          # nothing asked yet: leave the queue alone
            return
        with self.lock:
            try:
                h = self.agent.on_track_change(prev, skipped)
                if h and h.get("added"):
                    self.note(f"back to your radio, from {h['seed'].get('title')}")
                rec = self.agent.on_queue_review()
                if any(c["tool"] in ("remove_from_queue", "add_to_queue") for c in rec["tool_calls"]):
                    self.note("queue updated: " + self._summary(rec))
            except Exception:
                traceback.print_exc()

    def listen(self):
        while True:
            try:
                m = json.loads(self.ws.recv())
            except Exception:                 # the laptop slept or the app restarted: connect again, keep the session
                while True:
                    time.sleep(3)
                    try:
                        with self.send_lock:
                            self.open()
                        self.install()
                        print("reconnected to YouTube Music", flush=True)
                        break
                    except Exception:
                        pass
                continue
            if m.get("method") == "Runtime.bindingCalled" and m["params"]["name"] == "steerSend":
                threading.Thread(target=self.handle_message, args=(m["params"]["payload"],), daemon=True).start()
            elif m.get("method") == "Page.loadEventFired":
                self.js(PANEL_JS)

    def watch(self):
        last, prev, since = None, None, time.time()
        while True:
            try:
                s = self.y.song() or {}
                vid = s.get("videoId")
                if vid and vid != last:
                    if last is not None:
                        # skipped = it stopped well before its end (wall clock; the app's elapsed time is unreliable)
                        dur = (prev or {}).get("songDuration") or 0
                        skipped = bool(dur) and (time.time() - since) < 0.6 * dur
                        name = f'{(prev or {}).get("title")} - {(prev or {}).get("artist")}'
                        if skipped:
                            self.session["skipped"].append(name)
                        self.session["played"].append(f'{s.get("title")} - {s.get("artist")}')
                        threading.Thread(target=self.review, args=(prev, skipped), daemon=True).start()
                    last, prev, since = vid, s, time.time()
            except Exception:
                pass
            time.sleep(1.5)


def main():
    b = AppBridge()
    b.install()
    threading.Thread(target=b.watch, daemon=True).start()
    print("Steer is running in YouTube Music. Click the S button.", flush=True)
    b.listen()


if __name__ == "__main__":
    main()
