"""How long a request stays in force. A request gives Steer the next `size` upcoming tracks to shape; the window
shrinks by one with every track that plays. When it reaches zero Steer hands the queue back to YouTube Music: a
fresh radio seeded from a track the listener was steered to and played through. Standing rules ("no live
versions") never expire, but they only ever remove tracks."""


class Horizon:
    def __init__(self, size=10, rule_reach=3):
        self.size, self.rule_reach = size, rule_reach
        self.left = 0            # upcoming positions Steer may still shape (0 = hands off)
        self.rules = []          # standing rules, kept for the whole session
        self.kept = []           # tracks played through while a window was open: hand-off seed candidates
        self.edits = 0           # tracks Steer added or removed under the current request
        self.handoffs = 0
        self.requests = 0

    @property
    def open(self):
        return self.left > 0

    def on_request(self):
        """The first request opens the full window. A follow-up (a correction) reopens at least half of it."""
        if self.requests == 0:
            self.left, self.kept, self.edits = self.size, [], 0
        else:
            self.left = max(self.left, self.size // 2)
        self.requests += 1

    def on_track(self, track, skipped):
        """A track finished or was skipped. Returns True when the window has just closed (time to hand off)."""
        if not self.open:
            return False
        if skipped:
            return False                                   # a skipped track doesn't use up the window
        if track and track.get("videoId"):
            self.kept.append(track)
        self.left -= 1
        return self.left == 0

    def seed(self, fallback=None):
        """The track to restart YouTube's radio from: the last one played through under this request."""
        return self.kept[-1] if self.kept else fallback

    def reach(self):
        """How many upcoming positions may be removed from right now."""
        return self.left if self.open else (self.rule_reach if self.rules else 0)
