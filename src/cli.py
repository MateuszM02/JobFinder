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
  job-finder                                    open the localhost config & 2-mode filter web UI (http://127.0.0.1:8765)
  job-finder --port 9000 --no-browser           start the web UI on port 9000 without opening a browser
  job-finder --cli                              run the CLI scraping & AI ranking pipeline with YourData/
  job-finder --cli --offers-to-scrape 200       run a quick CLI search on fewer offers
  job-finder --cli --websites justjoin.it       search only one of the websites in websites.toml
  job-finder --cli --analysis-model opus        override the report model for one CLI run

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
        description="Opens the localhost JobFinder Config & Filter Studio by default, or runs the CLI job-search "
                    "pipeline with --cli (writing reports to FoundJobs/). Pipeline options override YourData/settings.toml "
                    "for that run only.",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,          # "--offers" must not quietly mean one of several options
    )
    parser.add_argument("--version", action="version", version=f"job-finder {_version()}",
                        help="show program version and exit")

    mode_group = parser.add_argument_group("mode options")
    mode_group.add_argument("--cli", action="store_true",
                            help="run the CLI scraping & AI ranking pipeline using your current YourData/ files")
    mode_group.add_argument("--web", action="store_true",
                            help="open the localhost config & 2-mode filter web UI (default when run with no flags)")

    web_group = parser.add_argument_group("web UI options")
    web_group.add_argument("--host", default=None, metavar="HOST",
                           help="bind host for the localhost web UI (default: 127.0.0.1)")
    web_group.add_argument("--port", type=_count, default=None, metavar="PORT",
                           help="bind port for the localhost web UI (default: 8765)")
    web_group.add_argument("--no-browser", action="store_true",
                           help="start the web UI without automatically opening a browser tab")

    cli_group = parser.add_argument_group("CLI pipeline options (override YourData/settings.toml for one run)")
    cli_group.add_argument("--websites", type=_names, metavar="A,B",
                           help='search only these websites of websites.toml, comma-separated (e.g. "justjoin.it")')
    kinds = {"count": (_count, "N"), "text": (_text, "MODEL")}
    for setting in SETTINGS_SPEC:
        convert, metavar = kinds[setting.kind]
        cli_group.add_argument(setting.option, type=convert, metavar=metavar, dest=setting.name,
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

    has_pipeline_opts = bool(args["websites"]) or any(args[s.name] is not None for s in SETTINGS_SPEC)
    has_web_opts = args["host"] is not None or args["port"] is not None or args["no_browser"]

    if args["cli"] and args["web"]:
        parser.error("--cli and --web cannot be used together")
    if args["web"] and has_pipeline_opts:
        parser.error("--web cannot be combined with CLI search options (use --cli instead)")
    if args["cli"] and has_web_opts:
        parser.error("--host, --port and --no-browser are web UI options and cannot be used with --cli")
    if has_pipeline_opts and has_web_opts:
        parser.error("--host, --port and --no-browser cannot be combined with CLI search options")

    run_cli_mode = args["cli"] or has_pipeline_opts
    if not run_cli_mode:
        import web_ui  # noqa: PLC0415

        return web_ui.serve(
            host=args["host"] or "127.0.0.1",
            port=args["port"] or 8765,
            open_browser=not args["no_browser"],
        )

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
