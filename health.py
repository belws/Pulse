"""Read the Roblox health bar from unscaled 256px BGRA corner captures."""


def pixel(frame, x, y):
    i = (256*y + x)*4
    b,g,r = frame[i:i+3]
    return r,g,b


def hud(left):
    # The yellow border and red interior of the SPTS Classic button.
    def yellow(x,y):
        r,g,b = pixel(left,x,y)
        return r > 190 and g > 140 and b < 90
    return (sum(yellow(x,13) for x in range(235,256)) >= 15
            and sum(pixel(left,x,19)[0] > 170 and pixel(left,x,19)[1] < 100
                    for x in range(235,256)) >= 15)


def read_bar(right):
    # 120px inner width, 16px from the client edge. Verify both dark rails.
    # A dark sky alone must not count as an empty health bar.
    rails = 0
    for x in range(129,233,4):
        middle = max(pixel(right,x,20))
        for y in (10,29):
            rail = max(pixel(right,x,y))
            rails += rail <= 60 and middle >= rail+24
    if rails < 40:
        return None if rails < 15 else "unknown"

    def filled(x):
        r,g,b = pixel(right,x,20)
        return max(r,g) >= 145 and max(r,g)-b >= 60
    width = 0
    while width < 120 and filled(120+width):
        width += 1
    if any(filled(x) for x in range(122+width,239)):
        return "unknown"
    if not width and not (32 <= max(pixel(right,180,20)) <= 175):
        return "unknown"
    return "low_hp" if width <= 24 else "partial"


class Health:
    def __init__(self):
        self.latched = None
        self.reset()

    def reset(self):
        self.candidate = None
        self.count = 0
        self.next_sample = 0

    def observe(self, state, node):
        if state != self.candidate:
            self.candidate = state
            self.count = 0
        self.count += 1
        if state == "unknown" or self.count < (6 if state == "full_hp" else 2):
            return None
        if self.latched != state:
            self.latched = None
            if node.get(state):
                return state
        return None
