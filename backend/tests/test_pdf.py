"""Tests for starting the PDF program, with its limits. The program is real."""

import asyncio
import os
import sys
import time
from importlib import import_module
from pathlib import Path

import pytest

from app.ingestion.limits import MEGABYTE, PdfLimits
from app.ingestion.pdf import UnreadablePdfError, extract_chunks
from tests.conftest import ReadLogs
from tests.files import make_pdf

LIMITS = PdfLimits(max_pages=20)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    path = tmp_path / "file.pdf"
    path.write_bytes(make_pdf(["Hello from page one.", "नमस्ते and hello from page two."]))
    return path


def cut_off(path: Path) -> None:
    path.write_bytes(path.read_bytes()[:-200])


def make_bomb(path: Path) -> None:
    """A small file with a page description of 200 MB."""
    pymupdf = import_module("pymupdf")
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((50, 50), "x")
        page_text = b"BT /helv 12 Tf (" + b"A" * 200_000_000 + b") Tj ET"
        document.update_stream(page.get_contents()[0], page_text, compress=True)
        document.save(path)
    assert path.stat().st_size < MEGABYTE


def replace_program(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, code: str) -> None:
    """Run other code instead of the real program."""
    script = tmp_path / "program.py"
    script.write_text(code)
    start = asyncio.create_subprocess_exec

    async def start_other(*command: str, **options: object) -> asyncio.subprocess.Process:
        return await start(sys.executable, str(script), **options)  # type: ignore[arg-type]

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start_other)


async def test_chunks_arrive(path: Path) -> None:
    chunks = await extract_chunks(path, LIMITS)

    assert [chunk.page for chunk in chunks] == [1, 2]
    assert chunks[0].text == "Hello from page one."


async def test_problem_is_explained_to_the_user(path: Path) -> None:
    cut_off(path)

    with pytest.raises(UnreadablePdfError, match="damaged, so parts of it could be missing"):
        await extract_chunks(path, LIMITS)


async def test_time_is_limited(path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A program that never ends and needs no memory, so only the time can stop it."""
    replace_program(monkeypatch, tmp_path, "while True: pass")
    started_at = time.monotonic()

    with pytest.raises(UnreadablePdfError, match="took too long"):
        await extract_chunks(path, PdfLimits(max_pages=20, seconds=2))

    assert time.monotonic() - started_at < 10


async def test_page_of_200_megabytes_is_stopped_soon(path: Path) -> None:
    """The real program. Windows has only the limit of time. On Linux the limit of memory
    can be reached first, on a fast machine. Which one wins does not matter: it ends."""
    make_bomb(path)
    started_at = time.monotonic()

    with pytest.raises(UnreadablePdfError, match="took too long|could not be read|damaged"):
        await extract_chunks(path, PdfLimits(max_pages=20, seconds=4))

    assert time.monotonic() - started_at < 10


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such limit. Runs in Docker.")
async def test_memory_is_limited(path: Path) -> None:
    limits = PdfLimits(max_pages=20, memory_bytes=600 * MEGABYTE)
    assert len(await extract_chunks(path, limits)) == 2  # it is enough for normal files

    make_bomb(path)

    with pytest.raises(UnreadablePdfError, match="could not be read|damaged"):
        await extract_chunks(path, limits)


async def test_size_of_the_answer_is_limited(
    path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Even if the program itself was taken over and writes without end."""
    replace_program(
        monkeypatch, tmp_path, "import sys\nwhile True: sys.stdout.write('x' * 1000000)"
    )
    limits = PdfLimits(max_pages=20, max_output_bytes=3 * MEGABYTE)
    started_at = time.monotonic()

    with pytest.raises(UnreadablePdfError, match="too much text"):
        await extract_chunks(path, limits)

    assert time.monotonic() - started_at < 10


VALID = '{"chunks": [{"page": 1, "text": "x", "tokens": [1]}]}'


@pytest.mark.parametrize(
    "code",
    [
        "import os; os.abort()",
        "raise MemoryError",
        f"print({VALID[:20]!r})",  # cut off
        f"print({VALID.replace('1', '0', 1)!r})",  # page 0
        f"print({VALID!r}); raise SystemExit(1)",
    ],
)
async def test_crash_or_nonsense_is_never_a_result(
    path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    replace_program(monkeypatch, tmp_path, code)

    with pytest.raises(UnreadablePdfError, match="could not be read"):
        await extract_chunks(path, LIMITS)


async def test_impossible_answer_is_our_problem(
    path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for answer in ('{"chunks": []}', '{"chunks": [{"page": 1, "text": "x", "tokens": %s}]}'):
        code = f"print('''{answer.replace('%s', str([1] * 513))}''')"
        with monkeypatch.context() as only_here:
            replace_program(only_here, tmp_path, code)
            with pytest.raises(RuntimeError, match="impossible"):
                await extract_chunks(path, LIMITS)


async def test_program_gets_no_secrets(
    path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    seen = tmp_path / "seen"
    replace_program(
        monkeypatch, tmp_path, f"import os; open({str(seen)!r}, 'w').write(str(dict(os.environ)))"
    )

    with pytest.raises(UnreadablePdfError):
        await extract_chunks(path, LIMITS)

    assert "PATH" in seen.read_text()
    for name in ("OPENAI", "JWT", "DATABASE", "sk-secret"):
        assert name not in seen.read_text()


async def test_program_is_stopped_with_the_job(
    path: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    replace_program(monkeypatch, tmp_path, "import time; time.sleep(60)")
    processes: list[asyncio.subprocess.Process] = []
    start = asyncio.create_subprocess_exec

    async def remember(*command: str, **options: object) -> asyncio.subprocess.Process:
        processes.append(await start(*command, **options))  # type: ignore[arg-type]
        return processes[-1]

    monkeypatch.setattr(asyncio, "create_subprocess_exec", remember)
    task = asyncio.create_task(extract_chunks(path, LIMITS))
    await asyncio.sleep(1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert processes[0].returncode is not None


async def test_log_contains_no_text(path: Path, read_logs: ReadLogs) -> None:
    await extract_chunks(path, LIMITS)

    assert "pdf_extracted" in str(read_logs())
    assert "Hello" not in str(read_logs())
