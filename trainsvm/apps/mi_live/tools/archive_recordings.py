"""Put recordings made BEFORE the day-wise archive existed into it, and show what is saved.
    C:\\Python313\\python.exe tools\\archive_recordings.py Pratham                 import data/mi_bci/Pratham
    C:\\Python313\\python.exe tools\\archive_recordings.py P01 --into Pratham      P01 is the same person
    C:\\Python313\\python.exe tools\\archive_recordings.py --list Pratham          show days / sessions / trials
Only copies (the originals stay). Runs already in data/subjects/ are never copied twice."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import milive  # noqa: E402,F401
from mibci import config as C  # noqa: E402
from milive import archive as AR  # noqa: E402
from milive import settings as S  # noqa: E402

args = sys.argv[1:]
into = args[args.index("--into") + 1] if "--into" in args else None
names = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or args[i - 1] != "--into")]
if not names:
    sys.exit(__doc__)
for name in names:
    if "--list" not in args:
        target = into or name
        if into:
            AR.add_alias(S.ARCHIVE_DIR, name, into)
        print(f"Importing data/mi_bci/{name} -> data/subjects/{AR.resolve_subject(target, S.ARCHIVE_DIR)}")
        made = AR.backfill(name, C.DATA_DIR, S.ARCHIVE_DIR, as_subject=target)
        print(f"  {len(made)} new session(s)")
    subj = AR.subject_dir(into or name, S.ARCHIVE_DIR)
    if (subj / "subject.json").exists():
        j = json.loads((subj / "subject.json").read_text())
        print(f"\n{j['subject']}: {j['total_trials']} trials of {j['trial_samples']} samples "
              f"({j['trial_window_s'][0]:+.0f}..{j['trial_window_s'][1]:+.0f} s around the cue)")
        for d in j["days"]:
            day = json.loads((subj / d["day"] / "day.json").read_text())
            print(f"  {d['day']}: " + ", ".join(f"{s['session']} ({s['kind']}, {s['runs']} runs, {s['trials']} trials)"
                                                for s in day["sessions"]))
