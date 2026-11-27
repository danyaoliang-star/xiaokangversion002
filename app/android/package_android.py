"""Package Android sources plus the shared backend; never include private runtime data."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'FamilyHealth-Android-source.zip'
SKIP = {'build', '.gradle', '.kotlin', '.idea', '__pycache__', '.runtime'}


def package():
    files = []
    for folder in (ROOT / 'android', ROOT / 'backend', ROOT / 'src'):
        for file in folder.rglob('*'):
            if not file.is_file() or any(part in SKIP for part in file.relative_to(ROOT).parts):
                continue
            if file.name == 'local.properties' or file.suffix in ('.keystore', '.jks', '.log', '.pyc'):
                continue
            files.append(file)
    files.extend(ROOT / name for name in ('build-android.ps1', 'open-android-studio.ps1', 'start-backend.ps1', 'start.ps1', '.env.example', 'README.md', 'package.json', 'package-lock.json', 'tsconfig.json', 'vite.config.ts', 'index.html'))
    workflow = ROOT.parent / '.github/workflows/android-native.yml'
    with ZipFile(OUTPUT, 'w', ZIP_DEFLATED) as archive:
        for file in sorted(files):
            archive.write(file, 'app/' + file.relative_to(ROOT).as_posix())
        archive.write(workflow, '.github/workflows/android-native.yml')
        names = archive.namelist()
        assert 'app/android/gradle/wrapper/gradle-wrapper.jar' in names
        assert not any('/.runtime/' in name or name.endswith('/.env') for name in names)
    print(f'Android source package: {OUTPUT.name}; {len(names)} files; no credentials or business data.')


if __name__ == '__main__':
    package()
