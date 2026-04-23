"""Standalone overlay preview — runs the RubyOverlay without the rest
of the app so you can see the cursor + pill design.

Usage:
    python preview_overlay.py

Moves the cursor around the screen every 2 seconds so you can see the
animation. Press Ctrl+C in the terminal to exit.
"""

import time
import random
from overlay import RubyOverlay

overlay = RubyOverlay()
overlay.start()

# Give the overlay thread time to create its window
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
    # Show the loading pulse first so you see the reload animation
    print("1/3 — loading pulse")
    overlay.show_loading("Locating: Insert Table")
    time.sleep(4)

    # Then switch to regular animated cursor, cycling through labels
    print("2/3 — animated cursor + pill")
    for i in range(20):
        x = random.randint(200, 1400)
        y = random.randint(200, 800)
        label = labels[i % len(labels)]
        overlay.animate_to(x, y, label)
        time.sleep(2.0)

    # Finally show an error briefly
    print("3/3 — error state (auto-clears in 3s)")
    overlay.show_error("Couldn't find that element")
    time.sleep(4)

except KeyboardInterrupt:
    print("\nExiting")
