"""The job-finder command. Its options override YourData/settings.toml for one run; mistakes are
explained (with the closest option name when one is mistyped) instead of a Python traceback."""
import argparse
import difflib
from importlib.metadata import PackageNotFoundError, version
import re
import sys

from settings_spec import SETTINGS_SPEC

EXAMPLES = """\
examples:
  job-finder                                    use YourData/settings.toml as it is
  job-finder --offers-to-scrape 200             a quick run on fewer offers
  job-finder --justjoin-listings krakow,remote --bulldogjob-cities "Kraków,Remote"
  job-finder --analysis-model opus

Your profile is in YourData/user_profile.toml, your settings in YourData/settings.toml,
the reports are saved in FoundJobs/."""


def _version():
    try:
        return version("job-finder")
    except PackageNotFoundError:
        return "(not installed: run install.ps1 / install.sh)"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        hint = ""
        options = [o for action in self._actions for o in action.option_strings if o.startswith("--")]
        if "unrecognized" in message:
            for typed in re.findall(r"(--?[\w-]+)", message.split(":", 1)[-1]):
                close = difflib.get_close_matches(typed.split("=")[0], options, n=1, cutoff=0.6)
                if close:
                    hint += f"\n  did you mean {close[0]} instead of {typed}?"
            if not hint:
                hint = "\n  job-finder takes only --options with their values, e.g. --offers-to-scrape 200"
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: {message}{hint}\nRun '{self.prog} --help' to see every option.\n")


def _count(text):
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be a whole number, 1 or more (got {text!r})")
    return value


def _names(text):
    names = [name.strip() for name in text.split(",")]
    if not all(names):
        raise argparse.ArgumentTypeError(f'must be names separated by commas, e.g. "Wrocław,Remote" (got {text!r})')
    return names


def _text(text):
    if not text.strip():
        raise argparse.ArgumentTypeError("must not be empty")
    return text.strip()


def build_parser():
    parser = Parser(
        prog="job-finder",
        description="Finds the job offers that fit your profile and writes a report on them (FoundJobs/). "
                    "Every option overrides the same setting in YourData/settings.toml, for this run only.",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,          # "--offers" must not quietly mean one of several options
    )
    parser.add_argument("--version", action="version", version=f"job-finder {_version()}")
    kinds = {"count": (_count, "N"), "names": (_names, "A,B"), "text": (_text, "MODEL")}
    for setting in SETTINGS_SPEC:
        convert, metavar = kinds[setting.kind]
        parser.add_argument(setting.option, type=convert, metavar=metavar, dest=setting.name,
                            help=f"{setting.help} (settings.toml: {setting.name})")
    return parser


def _utf8_console():
    """Windows consoles default to a legacy code page that turns Polish letters into '?'."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv=None):
    _utf8_console()
    parser = build_parser()
    args = vars(parser.parse_args(argv))

    import configuration  # noqa: PLC0415 - only now: it reads settings.toml, which --help must not need

    overrides = {s.keys: args[s.name] for s in SETTINGS_SPEC if args[s.name] is not None}
    if found := configuration.apply_overrides(overrides):
        given = ", ".join(s.option for s in SETTINGS_SPEC if s.keys in overrides)
        parser.error(f"with {given}: " + "; ".join(found))
    if overrides:
        print("[INFO] For this run: " + ", ".join(f"{s.name} = {args[s.name]}" for s in SETTINGS_SPEC if s.keys in overrides))

    import main as job_finder  # noqa: PLC0415 - after the overrides, so every step sees them

    try:
        job_finder.full_pipeline()
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 130
    except RuntimeError as e:             # the scraper or the Claude CLI failed: say what, not where
        print(f"\njob-finder: error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
