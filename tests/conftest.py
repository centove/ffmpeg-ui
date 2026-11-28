import os

# Allow GUI tests to run without a display (CI, headless machines).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
