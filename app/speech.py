"""Isolated offline decoder and Whisper worker. Writes only private result files."""
import json
import os
from pathlib import Path
import sys
import wave


def transcribe(source, destination, model_path, max_minutes=90):
    import av
    import numpy as np
    from faster_whisper import WhisperModel
    destination = Path(destination)
    chunks = []
    samples = 0
    resampler = av.AudioResampler(format='s16', layout='mono', rate=16000)
    with av.open(str(source), mode='r', options={'protocol_whitelist': 'file,pipe', 'format_whitelist': 'wav,mp3,mov,ogg,flac,aiff,aac,matroska,webm,amr'}) as container:
        if not container.streams.audio:
            raise ValueError('В файле нет звуковой дорожки.')
        for frame in container.decode(audio=0):
            for pcm in resampler.resample(frame):
                values = pcm.to_ndarray().reshape(-1).copy()
                samples += len(values)
                if samples > max_minutes * 60 * 16000:
                    raise ValueError('Запись длиннее 90 минут. Раздели её на части.')
                chunks.append(values)
        for pcm in resampler.resample(None):
            values = pcm.to_ndarray().reshape(-1).copy()
            samples += len(values)
            if samples > max_minutes * 60 * 16000:
                raise ValueError('Запись длиннее 90 минут. Раздели её на части.')
            chunks.append(values)
    if not chunks or samples < 800:
        raise ValueError('Запись слишком короткая или пустая.')
    pcm = np.concatenate(chunks)
    playback = destination.parent / 'playback.wav'
    with wave.open(str(playback), 'wb') as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(pcm.astype('<i2').tobytes())
    playback.chmod(0o600)
    peaks = [round(float(np.max(np.abs(piece.astype(np.float32)))) / 32768, 4)
             for piece in np.array_split(pcm, min(80, len(pcm)))]
    model_path = Path(model_path)
    if not (model_path / 'model.bin').is_file():
        raise ValueError('Локальная модель распознавания не найдена.')
    model = WhisperModel(str(model_path), device='cpu', compute_type='int8',
                         cpu_threads=min(os.cpu_count() or 2, 4), local_files_only=True)
    segments, info = model.transcribe(pcm.astype(np.float32) / 32768, beam_size=3,
        vad_filter=True, condition_on_previous_text=False, temperature=0)
    result_segments = [{'start': round(s.start, 2), 'end': round(s.end, 2), 'text': s.text.strip()}
                       for s in segments if s.no_speech_prob < .8 and s.text.strip()]
    text = ' '.join(s['text'] for s in result_segments)
    if not text:
        raise ValueError('Не удалось разобрать речь. Проверь запись или повтори обработку.')
    if len(text) > 250000:
        raise ValueError('Текст слишком длинный. Раздели запись на части.')
    with destination.open('w') as stream:
        json.dump({'text': text, 'segments': result_segments, 'duration': samples / 16000,
                   'language': info.language, 'peaks': peaks}, stream, ensure_ascii=False)
    destination.chmod(0o600)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        transcribe(*sys.argv[1:4])
    except ValueError as error:
        Path(sys.argv[2]).with_suffix('.error.json').write_text(json.dumps({'error': str(error)}, ensure_ascii=False))
        raise SystemExit(2)
    except Exception:
        Path(sys.argv[2]).with_suffix('.error.json').write_text(json.dumps({'error': 'Не удалось прочитать аудио или запустить распознавание.'}, ensure_ascii=False))
        raise SystemExit(3)
