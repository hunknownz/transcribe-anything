"""
Fetches audio and handles transcoding it for it.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from transcribe_anything.util import PROCESS_TIMEOUT
from transcribe_anything.ytldp_download import ytdlp_download


def _resolve_ffmpeg_binaries() -> list[str]:
    """Return a list of ffmpeg binaries to try, preferring system binaries."""
    candidates: list[str] = []

    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        candidates.append(system_ffmpeg)

    static_ffmpeg_path = shutil.which("static_ffmpeg")
    if static_ffmpeg_path is None:
        try:
            from static_ffmpeg import add_paths as static_ffmpeg_add_paths  # type: ignore

            static_ffmpeg_add_paths()
            static_ffmpeg_path = shutil.which("static_ffmpeg")
        except Exception:
            static_ffmpeg_path = None

    if static_ffmpeg_path and static_ffmpeg_path not in candidates:
        candidates.append(static_ffmpeg_path)

    return candidates


def _convert_to_wav(inpath: str, outpath: str, speech_normalization: bool = False) -> None:
    """Converts a file to wav."""
    # static_ffmpeg -y -i C:\Users\niteris\AppData\Local\Temp\tmp3xhzm1sn\out.webm -filter:a "speechnorm=e=12.5:r=0.00001:l=1" -acodec pcm_s16le -ar 44100 -ac 1 C:\Users\niteris\AppData\Local\Temp\tmpu32zsjov.wav

    tmpwav = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)  # pylint: disable=consider-using-with
    tmpwav.close()
    tmpwavepath = tmpwav.name

    ffmpeg_candidates = _resolve_ffmpeg_binaries()

    if not ffmpeg_candidates:
        raise RuntimeError(
            "No ffmpeg binary available. Install static-ffmpeg via 'pipx runpip transcribe-anything install "
            "--upgrade static-ffmpeg' or ensure ffmpeg is on PATH."
        )

    conversion_success = False
    last_error: RuntimeError | None = None

    for idx, ffmpeg_path in enumerate(ffmpeg_candidates):
        if Path(ffmpeg_path).name == "static_ffmpeg":
            sys.stderr.write("Info: Trying bundled static_ffmpeg binary\n")
        else:
            sys.stderr.write(f"Info: Trying ffmpeg binary at {ffmpeg_path}\n")

        cmd_list = [ffmpeg_path, "-y", "-i", str(inpath)]
        if speech_normalization:
            cmd_list += [
                "-filter:a",
                "speechnorm=e=12.5:r=0.00001:l=1",
            ]
        cmd_list += ["-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1", str(tmpwavepath)]
        cmd = subprocess.list2cmdline(cmd_list)
        print(f"Running:\n  {cmd}")

        if os.path.exists(tmpwavepath):
            try:
                os.remove(tmpwavepath)
            except OSError:
                pass

        try:
            result = subprocess.run(
                cmd_list,
                shell=False,
                check=False,
                capture_output=True,
                timeout=PROCESS_TIMEOUT,
                text=True,
            )
        except OSError as exc:
            last_error = RuntimeError(
                f"Failed to execute ffmpeg binary '{ffmpeg_path}': {exc}"
            )
            if idx == len(ffmpeg_candidates) - 1:
                raise last_error
            sys.stderr.write(
                f"Warning: {exc}. Attempting next available ffmpeg binary.\n"
            )
            continue

        stdout = result.stdout.strip()
        stderr = result.stderr.strip()

        if result.returncode != 0:
            last_error = RuntimeError(
                "ffmpeg failed to convert audio.\n"
                f"Command: {cmd}\n"
                f"Return code: {result.returncode}\n"
                f"STDOUT: {stdout}\n"
                f"STDERR: {stderr}"
            )
            if idx == len(ffmpeg_candidates) - 1:
                raise last_error
            sys.stderr.write(
                "Warning: ffmpeg conversion failed, trying alternate binary.\n"
            )
            continue

        if not os.path.exists(tmpwavepath) or os.path.getsize(tmpwavepath) == 0:
            last_error = RuntimeError(
                "ffmpeg produced no output.\n"
                f"Command: {cmd}\n"
                f"STDOUT: {stdout}\n"
                f"STDERR: {stderr}"
            )
            if idx == len(ffmpeg_candidates) - 1:
                raise last_error
            sys.stderr.write(
                "Warning: ffmpeg produced no output, trying alternate binary.\n"
            )
            continue

        conversion_success = True
        break

    if not conversion_success:
        assert last_error is not None
        raise last_error

    if os.path.exists(outpath):
        os.remove(outpath)
    # os.rename(tmpwavepath, outpath)
    # overwrite file at outpath
    shutil.copyfile(tmpwavepath, outpath)
    assert os.path.exists(outpath), f"The expected file {outpath} doesn't exist"


def fetch_audio(url_or_file: str, out_wav: str) -> None:
    """Fetches from the internet or from a local file and outputs a wav file."""
    assert out_wav.endswith(".wav")
    if url_or_file.startswith("http") or url_or_file.startswith("ftp"):
        with tempfile.TemporaryDirectory() as tmpdir:
            print(f"Using temporary directory {tmpdir}")
            downloaded_file = ytdlp_download(url_or_file, os.path.abspath(tmpdir))
            print("Downloaded file: ", downloaded_file)
            _convert_to_wav(downloaded_file, out_wav, speech_normalization=True)
        sys.stderr.write("Downloading complete.\n")
        assert os.path.exists(out_wav), f"The expected file {out_wav} doesn't exist"
    else:
        assert os.path.isfile(url_or_file)
        abspath = os.path.abspath(url_or_file)
        out_wav_abs = os.path.abspath(out_wav)
        ffmpeg_candidates = _resolve_ffmpeg_binaries()
        if not ffmpeg_candidates:
            raise RuntimeError(
                "No ffmpeg binary available. Install static-ffmpeg via 'pipx runpip transcribe-anything install "
                "--upgrade static-ffmpeg' or ensure ffmpeg is on PATH."
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            success = False
            last_error: RuntimeError | None = None
            for idx, ffmpeg_path in enumerate(ffmpeg_candidates):
                if Path(ffmpeg_path).name == "static_ffmpeg":
                    sys.stderr.write("Info: Trying bundled static_ffmpeg binary\n")
                else:
                    sys.stderr.write(f"Info: Trying ffmpeg binary at {ffmpeg_path}\n")

                cmd_list = [
                    ffmpeg_path,
                    "-y",
                    "-i",
                    str(abspath),
                    "-acodec",
                    "pcm_s16le",
                    "-ar",
                    "16000",
                    "-ac",
                    "1",
                    "out.wav",
                ]
                cmd_str = subprocess.list2cmdline(cmd_list)
                sys.stderr.write(f"Running:\n  {cmd_str}\n")
                try:
                    result = subprocess.run(
                        cmd_list,
                        cwd=tmpdir,
                        shell=False,
                        check=False,
                        capture_output=True,
                        timeout=PROCESS_TIMEOUT,
                        text=True,
                    )
                except OSError as exc:
                    last_error = RuntimeError(
                        f"Failed to execute ffmpeg binary '{ffmpeg_path}': {exc}"
                    )
                    if idx == len(ffmpeg_candidates) - 1:
                        raise last_error
                    sys.stderr.write(
                        f"Warning: {exc}. Attempting next available ffmpeg binary.\n"
                    )
                    continue

                stdout = (result.stdout or "").strip()
                stderr = (result.stderr or "").strip()
                if result.returncode != 0:
                    last_error = RuntimeError(
                        "ffmpeg failed to convert audio.\n"
                        f"Command: {cmd_str}\n"
                        f"Return code: {result.returncode}\n"
                        f"STDOUT: {stdout}\n"
                        f"STDERR: {stderr}"
                    )
                    if idx == len(ffmpeg_candidates) - 1:
                        raise last_error
                    sys.stderr.write(
                        "Warning: ffmpeg conversion failed, trying alternate binary.\n"
                    )
                    continue

                generated_file = os.path.join(tmpdir, "out.wav")
                if not os.path.exists(generated_file) or os.path.getsize(generated_file) == 0:
                    last_error = RuntimeError(
                        "ffmpeg produced no output.\n"
                        f"Command: {cmd_str}\n"
                        f"STDOUT: {stdout}\n"
                        f"STDERR: {stderr}"
                    )
                    if idx == len(ffmpeg_candidates) - 1:
                        raise last_error
                    sys.stderr.write(
                        "Warning: ffmpeg produced no output, trying alternate binary.\n"
                    )
                    continue

                shutil.copyfile(generated_file, out_wav_abs)
                success = True
                break

            if not success:
                assert last_error is not None
                raise last_error
        assert os.path.exists(out_wav), f"The expected file {out_wav} doesn't exist"


def unit_test() -> None:
    """Runs the program."""
    url = "https://www.youtube.com/watch?v=8Wg8f2g_GQY"
    fetch_audio(url, "out.wav")


if __name__ == "__main__":
    unit_test()
