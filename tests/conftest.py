import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.update(DEFAULT_MODEL="mock", SANDBOX_MODE="local", SCHEDULER_ENABLED="0", MC_BROWSER_TIMEOUT_MS="3000")
