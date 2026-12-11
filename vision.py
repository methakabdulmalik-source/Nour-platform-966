"""Local OCR for authorized study material. No automatic answering or sending."""
import argparse
import csv
import io
import json
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from PIL import Image, ImageOps

STAGE = 'A.3'
MAX_BYTES = 12 * 1024 * 1024
MAX_PIXELS = 20_000_000
LANGUAGES = {'ar': 'ara', 'en': 'eng', 'mixed': 'eng+ara'}

@dataclass(frozen=True)
class OCRResult:
    text: str
    mean_word_confidence: float | None
    word_count: int
    needs_review: bool = True


def parse_tsv(raw: str) -> OCRResult:
    reader = csv.DictReader(io.StringIO(raw), delimiter='\t')
    required = {'level', 'block_num', 'par_num', 'line_num', 'conf', 'text'}
    if not reader.fieldnames or not required.issubset(reader.fieldnames):
        raise ValueError('INVALID OCR OUTPUT')
    lines, confidence = {}, []
    for row in reader:
        if row['level'] != '5' or not row['text'] or not row['text'].strip():
            continue
        score = float(row['conf'])
        if not 0 <= score <= 100:
            continue
        key = (row['block_num'], row['par_num'], row['line_num'])
        lines.setdefault(key, []).append(row['text'].strip())
        confidence.append(score)
    text = '\n'.join(' '.join(words) for words in lines.values())
    return OCRResult(text, round(sum(confidence)/len(confidence), 2) if confidence else None,
                     len(confidence))


def transcribe(path, language='mixed') -> OCRResult:
    if language not in LANGUAGES:
        raise ValueError('UNSUPPORTED LANGUAGE')
    path = Path(path)
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError('INVALID IMAGE SIZE OR PATH')
    # Decode only still images, never arbitrary document formats.
    with Image.open(path) as source:
        if source.format not in {'PNG', 'JPEG', 'WEBP'}:
            raise ValueError('UNSUPPORTED IMAGE FORMAT')
        if source.width * source.height > MAX_PIXELS or getattr(source, 'n_frames', 1) != 1:
            raise ValueError('IMAGE LIMIT EXCEEDED')
        image = ImageOps.exif_transpose(source).convert('RGBA')
        white = Image.new('RGBA', image.size, 'white')
        white.alpha_composite(image)
        image = ImageOps.autocontrast(ImageOps.grayscale(white.convert('RGB')))
    with tempfile.TemporaryDirectory(prefix='nour-ocr-') as directory:
        clean = Path(directory) / 'scan.png'
        image.save(clean)
        for segmentation in (('11', '6') if language == 'mixed' else ('6', '11')):
            result = subprocess.run(
                ['tesseract', str(clean), 'stdout', '-l', LANGUAGES[language],
                 '--psm', segmentation, 'tsv'], capture_output=True, text=True,
                encoding='utf-8', timeout=45, check=False)
            if result.returncode != 0:
                raise RuntimeError('LOCAL OCR FAILED; check Tesseract and language packs')
            if len(result.stdout) > 2_000_000:
                raise ValueError('OCR OUTPUT TOO LARGE')
            parsed = parse_tsv(result.stdout)
            if parsed.text:
                return parsed
        return parsed



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image')
    parser.add_argument('--language', choices=LANGUAGES, default='mixed')
    args = parser.parse_args()
    try:
        print(json.dumps(asdict(transcribe(args.image, args.language)), ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired, Image.DecompressionBombError) as exc:
        print('OCR ERROR:', type(exc).__name__)
        return 1

if __name__ == '__main__':
    raise SystemExit(main())
