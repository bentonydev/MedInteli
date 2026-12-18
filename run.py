"""Local launcher for MedInteli with automatic .venv activation and free-port selection."""

from __future__ import annotations

import argparse
import os
import socket
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _ensure_venv() -> None:
    """Re-exec with project .venv Python when available so Telethon/FastAPI are always loaded."""
    if os.getenv("MEDINTELI_SKIP_VENV_EXEC") == "1":
        return
    venv_dir = BASE_DIR / ".venv"
    venv_python = (
        venv_dir / "Scripts" / "python.exe" if os.name == "nt" else venv_dir / "bin" / "python"
    )
    if not venv_python.exists():
        return
    try:
        if Path(sys.prefix).resolve() != venv_dir.resolve():
            os.environ["MEDINTELI_SKIP_VENV_EXEC"] = "1"
            os.execv(str(venv_python), [str(venv_python), str(Path(__file__).resolve()), *sys.argv[1:]])
    except Exception:
        pass


_ensure_venv()

from dotenv import load_dotenv  # noqa: E402
import uvicorn  # noqa: E402

load_dotenv(BASE_DIR / ".env")


def is_port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def find_available_port(host: str, preferred_port: int, max_attempts: int = 50) -> int:
    for offset in range(max_attempts):
        candidate = preferred_port + offset
        if is_port_free(host, candidate):
            return candidate
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def main() -> None:
    parser = argparse.ArgumentParser(description="Iniciar servidor local MedInteli")
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("PORT", "8765")),
        help="Porta preferencial (padrão 8765; busca outra livre se estiver ocupada)",
    )
    args = parser.parse_args()

    chosen_port = find_available_port(args.host, args.port)
    if chosen_port != args.port:
        print(
            f"  [MedInteli] Porta {args.port} em uso por outro servidor local. "
            f"Usando porta livre {chosen_port}."
        )
    print(f"\n  MedInteli rodando em: http://{args.host}:{chosen_port}\n")
    uvicorn.run("app.main:app", host=args.host, port=chosen_port, reload=False)


if __name__ == "__main__":
    main()
