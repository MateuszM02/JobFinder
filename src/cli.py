"""The job-finder command. Its options override YourData/settings.toml (and --websites picks websites
from YourData/websites.toml) for one run; mistakes are
explained (with the closest option name when one is mistyped) instead of a Python traceback."""
import argparse
import difflib
from importlib.metadata import PackageNotFoundError, version
import re
import sys
import traceback

from settings_spec import SETTINGS_SPEC

EXAMPLES = """\
examples:
  job-finder                                    use YourData/settings.toml as it is
  job-finder --web                              open the localhost config & 2-mode filter UI (http://127.0.0.1:8765)
  job-finder --offers-to-scrape 200             a quick run on fewer offers
  job-finder --websites justjoin.it                only one of the websites in websites.toml
  job-finder --analysis-model opus

Your profile is in YourData/user_profile.toml, your settings in YourData/settings.toml, the job boards
to search in YourData/websites.toml; the reports are saved in FoundJobs/."""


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
        raise argparse.ArgumentTypeError(f'must be website addresses separated by commas, e.g. "bulldogjob.pl,justjoin.it" (got {text!r})')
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
    parser.add_argument("--web", action="store_true",
                        help="open the localhost config & 2-mode filter web UI instead of running a scrape")
    parser.add_argument("--host", default="127.0.0.1", metavar="HOST",
                        help="host for --web (default: 127.0.0.1)")
    parser.add_argument("--port", type=_count, default=8765, metavar="PORT",
                        help="port for --web (default: 8765)")
    parser.add_argument("--no-browser", action="store_true",
                        help="do not auto-open the browser with --web")
    parser.add_argument("--websites", type=_names, metavar="A,B",
                        help='search only these websites of websites.toml, comma-separated (e.g. "justjoin.it")')
    kinds = {"count": (_count, "N"), "text": (_text, "MODEL")}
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


def _in_step(job_finder):
    current = job_finder.CURRENT
    return f" in step {current['step']}/{job_finder.STEPS} ({current['text']})" if current["step"] else ""


def main(argv=None):
    _utf8_console()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and raw_argv[0] == "web":
        raw_argv = ["--web", *raw_argv[1:]]
    parser = build_parser()
    args = vars(parser.parse_args(raw_argv))

    if args["web"]:
        import web_ui  # noqa: PLC0415

        return web_ui.serve(host=args["host"], port=args["port"], open_browser=not args["no_browser"])

    import configuration  # noqa: PLC0415 - only now: it reads settings.toml, which --help must not need

    overrides = {s.keys: args[s.name] for s in SETTINGS_SPEC if args[s.name] is not None}
    if found := configuration.apply_overrides(overrides):
        given = ", ".join(s.option for s in SETTINGS_SPEC if s.keys in overrides)
        parser.error(f"with {given}: " + "; ".join(found))
    if args["websites"] and (found := configuration.select_websites(args["websites"])):
        parser.error("with --websites: " + "; ".join(found))
    if overrides or args["websites"]:
        chosen = [f"{s.name} = {args[s.name]}" for s in SETTINGS_SPEC if s.keys in overrides]
        if args["websites"]:
            chosen.append("websites = " + ", ".join(configuration.WEBSITES))
        print("[INFO] For this run: " + ", ".join(chosen))

    import main as job_finder  # noqa: PLC0415 - after the overrides, so every step sees them

    try:
        job_finder.full_pipeline()
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 130
    except RuntimeError as e:             # the scraper or the AI failed: say what, not where
        print(f"\njob-finder: error{_in_step(job_finder)}: {e}", file=sys.stderr)
        return 1
    except Exception:                     # a bug in JobFinder: the traceback says where
        print(f"\njob-finder: bug{_in_step(job_finder)}, please report it:", file=sys.stderr)
        traceback.print_exc()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
