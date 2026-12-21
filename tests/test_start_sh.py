"""start.sh: syntax, and which branch runs (Hub model, model.onnx / model.safetensors already on
the disk, Drive download, nothing). gdown, mkdir and python are replaced by fakes on PATH, so
nothing is downloaded, nothing is written to /data and no server starts."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "start.sh"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None or os.name == "nt",
                                reason="needs a POSIX bash (Git Bash / WSL paths differ on Windows)")


def test_bash_syntax():
    subprocess.run([BASH, "-n", str(SCRIPT)], check=True)


def test_script_uses_strict_mode_and_execs_uvicorn():
    s = SCRIPT.read_text()
    assert "set -e" in s and "exec python -m uvicorn api.main:app" in s


def _run(tmp_path, env_extra, files=()):
    fake = tmp_path / "bin"
    fake.mkdir()
    log = tmp_path / "calls.log"
    for name in ("gdown", "python", "mkdir"):
        p = fake / name
        p.write_text(f'#!/bin/sh\necho "{name} $*" >> "{log}"\n')
        p.chmod(0o755)
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    for f in files:
        (model_dir / f).write_bytes(b"x")
    env = {"PATH": f"{fake}:/usr/bin:/bin", "MODEL_DIR": str(model_dir), "HF_HOME": str(tmp_path / "hf"),
           "PORT": "9999", **env_extra}
    out = subprocess.run([BASH, str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30)
    calls = log.read_text().splitlines() if log.exists() else []
    return out, calls


@pytest.mark.parametrize("present", ["model.onnx", "model.safetensors"])
def test_model_on_disk_skips_download(tmp_path, present):
    out, calls = _run(tmp_path, {"MODEL_DRIVE_URL": "https://drive.example/folder"}, [present])
    assert out.returncode == 0, out.stderr
    assert "skipping download" in out.stdout
    assert not any(c.startswith("gdown") for c in calls)
    assert calls[-1] == "python -m uvicorn api.main:app --host 0.0.0.0 --port 9999"


def test_no_model_downloads_from_drive_into_model_dir(tmp_path):
    out, calls = _run(tmp_path, {"MODEL_DRIVE_URL": "https://drive.example/folder"})
    assert out.returncode == 0, out.stderr
    assert f"gdown --folder https://drive.example/folder -O {tmp_path / 'model'}" in calls
    assert not any("/data" in c for c in calls)                 # nothing outside MODEL_DIR / HF_HOME
    assert calls[-1].startswith("python -m uvicorn")


def test_older_gdown_subfolder_is_flattened(tmp_path):
    """Older gdown writes <-O>/<folder name>/...; start.sh moves the files up into MODEL_DIR."""
    out, calls = _run(tmp_path, {"MODEL_DRIVE_URL": "https://drive.example/folder"})
    fake = tmp_path / "bin"
    (fake / "gdown").write_text('#!/bin/sh\n/bin/mkdir -p "$4/roberta_v2_3"\n'
                                'echo "{}" > "$4/roberta_v2_3/config.json"\n'
                                'echo x > "$4/roberta_v2_3/model.onnx"\n')
    model = tmp_path / "model"
    for f in model.iterdir():
        f.unlink() if f.is_file() else None
    env = {"PATH": f"{fake}:/usr/bin:/bin", "MODEL_DIR": str(model), "HF_HOME": str(tmp_path / "hf"),
           "MODEL_DRIVE_URL": "https://drive.example/folder", "PORT": "1"}
    out = subprocess.run([BASH, str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert (model / "config.json").exists() and (model / "model.onnx").exists()


def test_no_model_no_url_warns_and_still_starts(tmp_path):
    out, calls = _run(tmp_path, {})
    assert out.returncode == 0 and "WARNING" in out.stdout
    assert not any(c.startswith("gdown") for c in calls) and calls[-1].startswith("python -m uvicorn")


def test_model_id_uses_hub_and_never_drive(tmp_path):
    out, calls = _run(tmp_path, {"MODEL_ID": "someone/model", "MODEL_DRIVE_URL": "https://drive.example/f"})
    assert out.returncode == 0 and "Hugging Face Hub" in out.stdout
    assert not any(c.startswith("gdown") for c in calls)


def test_download_failure_stops_the_boot(tmp_path):
    """set -e: a failed gdown must not start a server that silently has no model."""
    fake = tmp_path / "bin"
    out, calls = _run(tmp_path, {"MODEL_DRIVE_URL": "https://drive.example/folder"})
    (fake / "gdown").write_text("#!/bin/sh\nexit 3\n")
    log = tmp_path / "calls.log"
    log.unlink()
    env = {"PATH": f"{fake}:/usr/bin:/bin", "MODEL_DIR": str(tmp_path / "model"),
           "HF_HOME": str(tmp_path / "hf"), "MODEL_DRIVE_URL": "https://drive.example/folder"}
    out = subprocess.run([BASH, str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30)
    assert out.returncode != 0
    assert not any(c.startswith("python") for c in (log.read_text().splitlines() if log.exists() else []))
