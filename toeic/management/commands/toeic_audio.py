"""Sinh file MP3 cho phần nghe bằng giọng neural nhiều accent (Mỹ, Anh, Úc, Canada), cùng thuật ngữ, câu ví dụ
và bài đọc của tiếng Anh chuyên ngành.

    pip install edge-tts
    python manage.py toeic_audio            # sinh các câu còn thiếu
    python manage.py toeic_audio --prune    # xoá thêm các file không còn câu nào dùng
    python manage.py toeic_audio --dry-run  # chỉ đếm

Cần mạng: edge-tts gửi câu tiếng Anh của đề lên dịch vụ đọc văn bản của Microsoft Edge. Chỉ cần chạy trên
máy soạn nội dung; ứng dụng khi chạy chỉ phát file đã sinh, không cần edge-tts.
"""
import asyncio
import sys

from django.core.management.base import BaseCommand, CommandError

from toeic import audio, content


def wanted():
    """Mọi câu cần có file: {tên file: (giọng, câu)}."""
    clips = {}
    for group in content.group_index().values():
        if group['part'] <= 4:
            for clip in audio.group_lines(group):
                clips[clip['file']] = (clip['voice'], clip['text'])
    for lesson in content.dictations():
        for i, item in enumerate(lesson['items']):
            clip = audio.dictation_clip(item['text'], i)
            clips[clip['file']] = (clip['voice'], clip['text'])
    # Tiếng Anh chuyên ngành: thuật ngữ, câu ví dụ và bài đọc của từng bài
    from english import content as esp
    for course in esp.courses():
        for unit in course['units']:
            for word in unit['words']:
                for clip in audio.term_clips(word):
                    if clip:
                        clips[clip['file']] = (clip['voice'], clip['text'])
            for clip in audio.passage_lines(unit['id'], unit['reading']['paragraphs']):
                clips[clip['file']] = (clip['voice'], clip['text'])
    return clips


class Command(BaseCommand):
    help = 'Sinh file MP3 cho các câu phần nghe còn thiếu (cần gói edge-tts và kết nối mạng).'

    def add_arguments(self, parser):
        parser.add_argument('--prune', action='store_true', help='Xoá file MP3 không còn được dùng')
        parser.add_argument('--dry-run', action='store_true', help='Chỉ đếm, không sinh hay xoá gì')
        parser.add_argument('--jobs', type=int, default=6, help='Số câu sinh song song (mặc định 6)')
        parser.add_argument('--limit', type=int, default=0, help='Chỉ sinh tối đa chừng này câu')

    def handle(self, *args, **options):
        for stream in (sys.stdout, sys.stderr):          # console Windows mặc định không in được tiếng Việt
            if hasattr(stream, 'reconfigure'):
                stream.reconfigure(encoding='utf-8', errors='replace')
        clips = wanted()
        have = {p.name for p in audio.AUDIO_DIR.glob('*.mp3')} if audio.AUDIO_DIR.is_dir() else set()
        missing = [(name, *clips[name]) for name in sorted(set(clips) - have)]
        orphans = sorted(have - set(clips))
        self.stdout.write(f'Cần {len(clips)} file · đã có {len(have & set(clips))} · thiếu {len(missing)} · thừa {len(orphans)}')
        if options['dry_run']:
            return
        if options['prune']:
            for name in orphans:
                (audio.AUDIO_DIR / name).unlink()
            self.stdout.write(f'Đã xoá {len(orphans)} file thừa.')
        if options['limit']:
            missing = missing[:options['limit']]
        if not missing:
            return
        try:
            import edge_tts
        except ImportError:
            raise CommandError('Thiếu gói edge-tts. Cài bằng: pip install edge-tts')
        audio.AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        failed = asyncio.run(self.generate(edge_tts, missing, max(1, options['jobs'])))
        audio.available.cache_clear()
        self.stdout.write(self.style.SUCCESS(f'Đã sinh {len(missing) - len(failed)} file.'))
        if failed:
            for name, error in failed[:10]:
                self.stderr.write(f'  {name}: {error}')
            raise CommandError(f'{len(failed)} câu không sinh được. Chạy lại lệnh để thử các câu còn thiếu.')

    async def generate(self, edge_tts, missing, jobs):
        gate, failed, done = asyncio.Semaphore(jobs), [], 0

        async def one(name, voice, text):
            nonlocal done
            target, temp = audio.AUDIO_DIR / name, audio.AUDIO_DIR / (name + '.part')
            async with gate:
                for attempt in range(3):
                    try:
                        await edge_tts.Communicate(text, voice).save(str(temp))
                        if temp.stat().st_size < 400:
                            raise ValueError('file rỗng')
                        temp.replace(target)
                        break
                    except Exception as exc:          # lỗi mạng hoặc dịch vụ từ chối: thử lại rồi ghi nhận
                        error = exc
                        await asyncio.sleep(1 + attempt * 2)
                else:
                    temp.unlink(missing_ok=True)
                    failed.append((name, f'{voice}: {error}'))
            done += 1
            if done % 100 == 0:
                self.stdout.write(f'  {done}/{len(missing)}')

        await asyncio.gather(*(one(*item) for item in missing))
        return failed
