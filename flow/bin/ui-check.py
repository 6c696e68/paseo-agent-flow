#!/usr/bin/env python3
"""UI checks for any web project, so a reviewer writes no browser script of its own.

  ui-check.py --url http://127.0.0.1:4310 --routes '/#/a,/#/b'           a server that already runs
  ui-check.py --start 'npm run dev -- --port {port}' --cwd DIR ...       starts it on a free port, stops it at the end
  ui-check.py --serve DIR ...                                            serves a finished static build;
                                                                         use this when several checks run at once, dev servers often lock the project

Sweep, for each route x width x theme: page renders, no console error, no failed request, no sideways overflow, screenshot.
Cases, with --cases FILE (JSON), each on a fresh page:
  [{"name": "menu", "route": "/#/a", "steps": [
     ["click", "role=button[name=\\"More\\"]"], ["expect", "role=menu", "visible"],
     ["press", "Escape"], ["expect", "role=menu", "hidden"]]}]
Steps: click hover focus tap SEL | press KEY | fill SEL TEXT | drag SEL DX DY | scroll SEL (into view) | wait MS (max 2000) | size W H
       expect SEL visible|hidden|focused|disabled|enabled|text=...|attr:NAME=VALUE|count=N
       eval JS (must become truthy)
SEL is a Playwright selector: css, role=button[name="x"], text=..., add ' >> nth=0' to pick one of several.
Results: pass; fail (the page is wrong; on 'nothing matches' look at the screenshot first, the selector may be);
script (bad syntax or several matches: fix the case, it says nothing about the page).
'hidden' also holds for a selector that never existed: expect 'visible' before it.
--themes emulates the colour scheme only; a site that stores its theme needs --theme-key too, else dark silently tests light.
A swept route fails when it shows the same text as a made-up route (not found, or a redirect to sign-in).
Exit 0 all pass, 1 some fail, 2 blocked, 3 only script errors. It waits for its turn; 75 means busy, nothing ran: run it again later. Rerun just what failed with --only NAME,NAME.
"""
import argparse, functools, glob, http.server, json, os, re, signal, socket, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
from pathlib import Path

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    # The default python3 may lack Playwright while another one has it.
    if not os.environ.get('UI_CHECK_REEXEC'):
        found = [os.environ.get('UI_CHECK_PYTHON'), *sorted(glob.glob('/Library/Frameworks/Python.framework/Versions/*/bin/python3'), reverse=True),
                 *sorted(glob.glob('/opt/homebrew/bin/python3*')), '/usr/bin/python3']
        for python in filter(None, found):
            if os.path.exists(python) and subprocess.run([python, '-c', 'import playwright'], capture_output=True).returncode == 0:
                os.execve(python, [python, *sys.argv], {**os.environ, 'UI_CHECK_REEXEC': '1'})
    print('blocked | no python3 with Playwright; set UI_CHECK_PYTHON')
    sys.exit(2)

STEP_MS = 3000


class Blocked(Exception):
    pass


class CaseError(Exception):
    """The case is wrong, not the page."""


class Missing(Exception):
    """Nothing matches: a broken page looks the same as a wrong selector, so it counts as fail."""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def send_head(self):
        path = self.path.split('?')[0]
        if '.' not in path.rsplit('/', 1)[-1] and not os.path.exists(self.translate_path(path)):
            self.path = '/index.html'  # a client-side route
        return super().send_head()

    def log_message(self, *args):
        pass


def until(read, seconds=STEP_MS / 1000):
    end = time.monotonic() + seconds
    while True:
        ok, seen = read()
        if ok or time.monotonic() > end:
            return ok, seen
        time.sleep(0.05)


def answers(url):
    try:
        urllib.request.urlopen(url, timeout=2).close()
        return True
    except urllib.error.HTTPError:
        return True
    except OSError:
        return False


def start(command, cwd, log):
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    if '{port}' not in command:
        raise Blocked('--start needs {port} in the command')
    process = subprocess.Popen(command.replace('{port}', str(port)), shell=True, cwd=cwd, stdout=log.open('w'), stderr=subprocess.STDOUT, start_new_session=True)
    end = time.monotonic() + 60
    while time.monotonic() < end:
        for host in ('127.0.0.1', 'localhost'):
            if answers(f'http://{host}:{port}/'):
                return process, f'http://{host}:{port}'
        if process.poll() is not None:
            break
        time.sleep(0.2)
    stop(process)
    raise Blocked(f'the server did not start: {log.read_text()[-900:]}')


def stop(process):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
            process.wait(5)
        except (ProcessLookupError, PermissionError):
            return
        except subprocess.TimeoutExpired:
            pass


def one(page, selector):
    """The single element a step acts on; anything else is a mistake in the case or a missing element."""
    target = page.locator(selector)
    try:
        ok, count = until(lambda: ((n := target.count()) > 0, n))
    except Error as error:
        raise CaseError(f'bad selector {selector}: {str(error)[:120]}')
    if not ok:
        raise Missing(f'nothing matches {selector}: missing on the page, or a wrong selector')
    if count > 1:
        raise CaseError(f"{count} elements match {selector}; add ' >> nth=0'")
    return target


def expect(page, selector, want):
    if want == 'hidden' or want.startswith('count='):
        target = page.locator(selector)
        if want == 'hidden':
            return until(lambda: ((n := target.filter(visible=True).count()) == 0, f'{n} visible'))
        return until(lambda: ((n := target.count()) == int(want[6:]), f'{n} found'))
    target = one(page, selector)
    if want == 'visible':
        return until(lambda: (target.is_visible(), 'visible' if target.is_visible() else 'hidden'))
    if want == 'focused':
        return until(lambda: (target.evaluate('e => e === document.activeElement'), page.evaluate('document.activeElement.outerHTML.slice(0, 120)')))
    if want in ('disabled', 'enabled'):
        return until(lambda: (target.is_disabled() == (want == 'disabled'), 'disabled' if target.is_disabled() else 'enabled'))
    if want.startswith('text='):
        return until(lambda: (want[5:] in (text := target.inner_text()), text[:120]))
    if want.startswith('attr:') and '=' in want:
        name, value = want[5:].split('=', 1)
        return until(lambda: ((seen := target.get_attribute(name)) == value, f'{name}={seen}'))
    raise CaseError(f'unknown expectation {want}')


def step(page, parts):
    """Runs one step; returns (ok, seen)."""
    try:
        verb, *args = parts
        if verb in ('click', 'hover', 'focus', 'tap'):
            target = one(page, args[0])
            if verb == 'focus':
                target.focus(timeout=STEP_MS)
                return True, ''
            try:
                getattr(target, verb)(timeout=STEP_MS)
            except Error as error:
                if 'does not support tap' in str(error):
                    raise CaseError('tap needs a width below 600')
                blocker = re.search(r'<[^\n]*intercepts pointer events', str(error))
                return False, blocker[0][:200] if blocker else f'the element cannot be used: {str(error)[:150]}'
        elif verb == 'press':
            page.keyboard.press(args[0])
        elif verb == 'fill':
            one(page, args[0]).fill(args[1], timeout=STEP_MS)
        elif verb == 'scroll':
            one(page, args[0]).scroll_into_view_if_needed(timeout=STEP_MS)
        elif verb == 'drag':
            target = one(page, args[0])
            target.scroll_into_view_if_needed(timeout=STEP_MS)
            box = target.bounding_box()
            x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
            page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x + float(args[1]), y + float(args[2]), steps=8); page.mouse.up()
        elif verb == 'wait':
            page.wait_for_timeout(min(int(args[0]), 2000))
        elif verb == 'size':
            page.set_viewport_size({'width': int(args[0]), 'height': int(args[1])})
        elif verb == 'expect':
            return expect(page, args[0], args[1])
        elif verb == 'eval':
            return until(lambda: (bool(value := page.evaluate(args[0])), value))
        else:
            raise CaseError(f'unknown step {verb}')
        return True, ''
    except (IndexError, ValueError, TypeError) as error:
        raise CaseError(f'malformed step: {error}')
    except Missing as error:
        return False, error
    except Error as error:
        raise CaseError(str(error)[:200])


class Checker:
    def __init__(self, browser, base, args, out):
        self.browser, self.base, self.args, self.out, self.rows = browser, base, args, out, []
        self.unknown, self.pages, self.checked = {}, {}, set()

    def add(self, screen, width, theme, check, verdict, seen=''):
        verdict = verdict if isinstance(verdict, str) else 'pass' if verdict else 'fail'
        self.rows.append((verdict, f"{screen} | {width} {theme} | {check} | {verdict} | {re.sub(chr(92) + 's+', ' ', str(seen))[:260]}"))

    def open(self, route, width, theme):
        options = {'viewport': {'width': width, 'height': 844 if width < 600 else 900}, 'has_touch': width < 600, 'color_scheme': theme}
        if self.args.storage:
            options['storage_state'] = self.args.storage
        context = self.browser.new_context(**options)
        if self.args.theme_key:
            context.add_init_script(f'try {{ localStorage.setItem({json.dumps(self.args.theme_key)}, {json.dumps(theme)}) }} catch {{}}')
        page = context.new_page()
        page.set_default_timeout(STEP_MS)
        log, allow = [], re.compile(self.args.allow) if self.args.allow else None

        def note(text):
            if '/favicon.ico' not in text and not (allow and allow.search(text)):
                log.append(text)
        page.on('console', lambda m: note(f"{m.type}: {m.text} {m.location.get('url', '')}") if m.type == 'error' else None)
        page.on('pageerror', lambda e: note(f'pageerror: {e}'))
        page.on('requestfailed', lambda r: note(f'request failed: {r.url}') if r.url.startswith(self.base) and 'ERR_ABORTED' not in str(r.failure) else None)
        try:
            page.goto(self.base + route, wait_until='load', timeout=20000)
            until(lambda: (bool(page.locator('body').inner_text().strip()), ''))
            page.wait_for_timeout(300)
        except Error:
            context.close()
            raise
        return context, page, log

    @staticmethod
    def text(page, route):
        """The text of the page without its own path, which a not-found page often repeats."""
        name = (route.partition('#')[2] or route).split('?')[0].strip('/')
        return re.sub(r'\s+', ' ', page.locator('body').inner_text().replace(name, '')).strip()

    def nowhere(self, route):
        """The text of a route that cannot exist, of the same style as this one; None where that makes no sense."""
        path, _, fragment = route.partition('#')
        if fragment.startswith('/') and fragment != '/':
            probe = f'{path}#/no-such-page-ui-check'
        elif not fragment and path.strip('/'):
            probe = '/no-such-page-ui-check'
        else:
            return None
        if probe not in self.unknown:
            context, page, _ = self.open(probe, 1280, 'light')
            self.unknown[probe] = self.text(page, probe)
            context.close()
        return self.unknown[probe]

    def shot(self, page, name):
        page.screenshot(path=self.out / (re.sub(r'[^\w.-]+', '-', name).strip('-') + '.png'), full_page=True)

    def sweep(self, route, width, theme):
        try:
            context, page, log = self.open(route, width, theme)
        except Error as error:
            return self.add(route, width, theme, 'page opens', False, error)
        try:
            text = page.locator('body').inner_text().strip()
            self.add(route, width, theme, 'page renders', bool(text), text[:80])
            heading = page.locator('h1').first.inner_text() if page.locator('h1').count() else 'none'
            self.pages[route] = f'{route} -> {page.url} | h1: {heading[:80]}'
            if width >= 600 or route not in self.checked:
                self.checked.add(route)
                page.set_viewport_size({'width': 1280, 'height': 900})
                self.add(route, width, theme, 'is a page of its own', self.text(page, route) != self.nowhere(route), f'{page.url}, h1: {heading[:80]}')
                page.set_viewport_size({'width': width, 'height': 844 if width < 600 else 900})
                page.wait_for_timeout(200)
            wide = page.evaluate('''() => {
              const w = document.documentElement.clientWidth, over = document.documentElement.scrollWidth - w;
              return over <= 0 ? '' : `${over}px too wide: ` + [...document.querySelectorAll('body *')].filter((e) => e.getBoundingClientRect().right > w + 1)
                .slice(0, 3).map((e) => [e.tagName.toLowerCase(), ...e.classList].join('.')).join(', ');
            }''')
            self.add(route, width, theme, 'no sideways overflow', not wide, wide)
            self.shot(page, f'{route}-{width}-{theme}')
            self.add(route, width, theme, 'no console error', not log, ' ; '.join(log[:3]))
        except Error as error:
            self.add(route, width, theme, 'page can be checked', False, error)
        finally:
            context.close()

    def case(self, case, width, theme):
        name = case['name']
        try:
            context, page, log = self.open(case['route'], width, theme)
        except Error as error:
            return self.add(name, width, theme, 'page opens', False, error)
        try:
            for number, parts in enumerate(case['steps'], 1):
                label = f"{number} {' '.join(map(str, parts))}"[:110]
                try:
                    ok, seen = step(page, parts)
                except CaseError as error:
                    self.add(name, width, theme, label, 'script', error)
                    break
                if parts[0] in ('expect', 'eval') or not ok:
                    self.add(name, width, theme, label, ok, seen)
                if not ok:
                    break
            self.shot(page, f'case-{name}-{width}-{theme}')
            self.add(name, width, theme, 'no console error', not log, ' ; '.join(log[:3]))
        except Error as error:
            self.add(name, width, theme, 'page can be checked', False, error)
        finally:
            context.close()


def load_cases(path):
    try:
        cases = json.loads(Path(path).read_text())
        assert isinstance(cases, list) and cases, 'a non-empty list is needed'
        for case in cases:
            assert {'name', 'route', 'steps'} <= set(case), 'each case needs name, route and steps'
            assert any(s[0] in ('expect', 'eval') for s in case['steps']), f"{case['name']} expects nothing, so it proves nothing"
        return cases
    except (OSError, ValueError, AssertionError, TypeError, IndexError) as error:
        raise Blocked(f'cases: {error}')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--url'); source.add_argument('--start'); source.add_argument('--serve', type=Path)
    parser.add_argument('--cwd', default='.', help='folder for --start')
    parser.add_argument('--routes', default='', help='comma list to sweep, e.g. /,/#/orders')
    parser.add_argument('--cases', help='JSON file with interactions')
    parser.add_argument('--only', default='', help='case names or routes to run again')
    parser.add_argument('--widths', default='390,1280'); parser.add_argument('--themes', default='light', help='light,dark')
    parser.add_argument('--case-widths', default='1280', help='widths for the cases')
    parser.add_argument('--theme-key', help='localStorage key that holds the theme; the colour scheme is always emulated')
    parser.add_argument('--storage', help='Playwright storage state file of a signed-in test user')
    parser.add_argument('--allow', help='regex of console messages that are expected')
    parser.add_argument('--limit', type=int, default=240, help='stop after this many seconds and report the rest as not run')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    gate = Path(__file__).resolve().with_name('heavy')
    if gate.exists() and not os.environ.get('HEAVY_HELD'):  # waits until there is memory for a browser
        os.environ.setdefault('HEAVY_NAME', 'ui-check')
        os.execv(sys.executable, [sys.executable, str(gate), sys.executable, *sys.argv])
    out = args.out or Path(tempfile.mkdtemp(prefix='ui-check-'))
    out.mkdir(parents=True, exist_ok=True)
    began, process, server, checker, missed = time.monotonic(), None, None, None, []
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so the server is stopped too
    split = lambda text: [part.strip() for part in text.split(',') if part.strip()]
    try:
        cases, only = load_cases(args.cases) if args.cases else [], split(args.only)
        jobs = [('sweep', r, int(w), t) for r in split(args.routes) for w in split(args.widths) for t in split(args.themes) if not only or r in only]
        jobs += [('case', c, int(w), split(args.themes)[0]) for c in cases for w in split(args.case_widths) if not only or c['name'] in only]
        if not jobs:
            raise Blocked('nothing to check: give --routes or --cases, and names that exist to --only')
        if args.start:
            process, base = start(args.start, args.cwd, out / 'server.log')
        elif args.serve:
            if not (args.serve / 'index.html').exists():
                raise Blocked(f'no index.html in {args.serve}')
            server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(args.serve)))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f'http://127.0.0.1:{server.server_port}'
        else:
            base = args.url.rstrip('/')
            if not answers(base + '/'):
                raise Blocked(f'nothing answers at {base}')
        with sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch(channel='chrome')
            except Error:
                try:
                    browser = playwright.chromium.launch()
                except Error as error:
                    raise Blocked(f'no browser starts: {str(error)[:200]}')
            checker = Checker(browser, base, args, out)
            for kind, what, width, theme in jobs:
                if time.monotonic() - began > args.limit:
                    missed.append(f"{what if kind == 'sweep' else what['name']} {width} {theme}")
                    continue
                getattr(checker, kind)(what, width, theme)
            browser.close()
    except PermissionError as error:
        print(f'blocked | this sandbox allows no server or browser ({error}); it says nothing about the page')
        return 2
    except Blocked as error:
        print(f'blocked | {error}')
        return 2
    finally:
        if process:
            stop(process)
        if server:
            server.shutdown()
    (out / 'results.txt').write_text('\n'.join(line for _, line in checker.rows) + '\n')
    bad = [line for verdict, line in checker.rows if verdict != 'pass']
    print('\n'.join(bad[:30] + ([f'... {len(bad) - 30} more in results.txt'] if len(bad) > 30 else [])))
    print('\n'.join(checker.pages.values()))
    if missed:
        print(f'not run, time limit: {", ".join(missed[:20])}')
    count = lambda verdict: sum(v == verdict for v, _ in checker.rows)
    print(f"{count('pass')} pass, {count('fail')} fail, {count('script')} script, {len(missed)} not run, {time.monotonic() - began:.0f} s | {out}/results.txt")
    return 1 if count('fail') else 3 if count('script') or missed else 0


if __name__ == '__main__':
    sys.exit(main())
