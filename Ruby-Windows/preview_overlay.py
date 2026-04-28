
import time
import random
from overlay import RubyOverlay

overlay = RubyOverlay()
overlay.start()

time.sleep(1.0)

labels = [
    "Ruby here",
    "Click File",
    "Select Insert Table",
    "Choose 3x3",
    "Type your heading",
    "Press Enter",
]

try:
    print("1/3 — loading pulse")
    overlay.show_loading("Locating: Insert Table")
    time.sleep(4)

    print("2/3 — animated cursor + pill")
    for i in range(20):
        x = random.randint(200, 1400)
        y = random.randint(200, 800)
        label = labels[i % len(labels)]
        overlay.animate_to(x, y, label)
        time.sleep(2.0)

    print("3/3 — error state (auto-clears in 3s)")
    overlay.show_error("Couldn't find that element")
    time.sleep(4)

except KeyboardInterrupt:
    print("\nExiting")
