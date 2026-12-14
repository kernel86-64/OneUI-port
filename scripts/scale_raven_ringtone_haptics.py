"""Attenuate the embedded haptic channel in the audited Samsung ringtone files."""
import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MEDIA = 'system/media/audio/ringtones/'
INPUT = ROOT / 'work/raven-ring-audit/ringtones'
OVERLAY = ROOT / 'out/stage/raven-samsung-ringtone-haptics-v1'
REPORT = ROOT / 'reports/raven-samsung-ringtone-haptics-v1.json'
GAIN = 0.18


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def probe(path):
    info = subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_entries',
        'stream=codec_name,channels,sample_rate,duration_ts:stream_tags', '-of', 'json', path,
    ])
    streams = json.loads(info)['streams']
    assert len(streams) == 1
    stream = streams[0]
    tags = {key.lower(): value for key, value in stream.pop('tags').items()
            if key.lower() != 'encoder'}
    assert stream['codec_name'] == 'vorbis' and stream['channels'] == 3
    assert tags['android_haptic'] == '1' and tags['album'] == 'Samsung'
    return stream, tags


def pcm(path):
    raw = subprocess.check_output([
        'ffmpeg', '-v', 'error', '-threads', '1', '-i', path,
        '-map', '0:a:0', '-f', 'f32le', '-',
    ])
    return np.frombuffer(raw, dtype='<f4').reshape(-1, 3)


def convert(source, dest):
    # FFmpeg remaps native Vorbis order [L, R, H] to [L, H, R] for
    # conventional 3.0 layouts. Encoding maps it back to the original order.
    expected = probe(source)
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        'ffmpeg', '-v', 'error', '-n', '-threads', '1', '-filter_threads', '1',
        '-i', source, '-map', '0:a:0', '-map_metadata', '0:s:0', '-af',
        f'pan=3.0|c0=c0|c1={GAIN}*c1|c2=c2', '-c:a', 'libvorbis', '-q:a', '10', dest,
    ], check=True)
    assert probe(dest) == expected, source
    before, after = pcm(source), pcm(dest)
    assert len(before) == len(after), source
    reference = before.copy()
    reference[:, 1] *= GAIN
    signal = np.mean(reference ** 2, axis=0)
    error = np.mean((reference - after) ** 2, axis=0)
    snr = 10 * np.log10(np.maximum(signal, 1e-14) / np.maximum(error, 1e-14))
    assert np.all(snr[[0, 2]] > 28), (source, snr)
    assert float(snr[1]) > 25, (source, snr)
    original_haptic_rms = float(np.sqrt(np.mean(before[:, 1] ** 2)))
    gain_measured = float(np.sqrt(np.mean(after[:, 1] ** 2))) / original_haptic_rms
    assert abs(gain_measured - GAIN) <= 0.006, (source, gain_measured)
    return dict(samples=len(before), actual_haptic_gain=gain_measured,
                audio_snr_db=[float(snr[0]), float(snr[2])],
                haptic_snr_db=float(snr[1]), sha256=digest(dest))


if __name__ == '__main__':
    source_report = ROOT / 'reports/raven-slim-v1/system-preserved.json'
    source_proof = json.loads(source_report.read_text())
    ringtones = {name: data for name, data in source_proof.items() if name.startswith(MEDIA)}
    assert len(ringtones) == 87
    assert not OVERLAY.exists() and not REPORT.exists()
    output = {}
    for name, data in sorted(ringtones.items()):
        source = INPUT / name.removeprefix(MEDIA)
        assert digest(source) == data[5], source
        output[name] = convert(source, OVERLAY/name)
    REPORT.write_text(json.dumps({'requested_gain': GAIN, 'ringtones': output}, indent=2)+'\n')
    print(f'{len(output)} ringtones verified, gain {GAIN:.0%}')
