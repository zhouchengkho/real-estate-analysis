from pathlib import Path


def load_env(path=".env"):
    """Load KEY=VALUE pairs from a .env file into os.environ (does not override existing vars)."""
    import os

    env_path = Path(path)
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())
