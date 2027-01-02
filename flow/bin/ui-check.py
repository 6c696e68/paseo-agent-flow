#!/usr/bin/env python3
"""UI checks for any web project, so a reviewer writes no browser script of its own.

  ui-check.py --url http://127.0.0.1:4310 --routes '/#/a,/#/b'           a server that already runs
  ui-check.py --start 'npm run dev -- --port {port}' --cwd DIR ...       starts it on a free port, stops it at the end
  ui-check.py --serve DIR ...                                            serves a finished static build;
                                                                         use this when several checks run at once, dev servers often lock the project

Sweep, for each route x width x theme: page renders, no console error, no failed request, no sideways overflow, screenshot.
A sweep of two or more pages also saves them side by side as one picture, sheet.jpg (the top of each page, small; twelve to a
picture): look at that one first and open a page's own picture only for what looks broken there. Every picture you open stays in your session.
  ui-check.py --sheet DIR [--out DIR]    no page is opened: the pictures of a folder side by side, the same way, for pictures that exist already
Cases, with --cases FILE (JSON), each on a fresh page:
  [{"name": "menu", "route": "/#/a", "steps": [
     ["click", "role=button[name=\\"More\\"]"], ["expect", "role=menu", "visible"],
     ["press", "Escape"], ["expect", "role=menu", "hidden"]]}]
Steps: click hover focus tap SEL | press KEY | fill SEL TEXT | select SEL OPTION (a <select>, by value or label)
       drag SEL DX DY | scroll SEL (into view) | wait MS (max 2000) | size W H
       expect SEL visible|hidden|focused|disabled|enabled|text=PART or text=/REGEX/|attr:NAME=VALUE|count=N
               disabled counts inert, on the control or on an element above it, also through a shadow host.
       eval JS (must become truthy: it is asked again until the step time is over, so it waits for a state)
       now JS  (must be truthy at this moment, asked once: for a state that passes by, such as a message that is
               replaced, a button that is off while a request runs, or a count that must not have risen)
               Both print what they got, so let the JS say what it saw: return [ok, seen], such as
               [box.scrollHeight <= box.clientHeight, `${box.scrollHeight} of ${box.clientHeight}`].
               A bare false fails without a reason and costs a second run. An Error the JS throws fails with its message.
               The JS is one expression, or statements that end in a return.
       same SEL MEASURES [PX]   every shown element that matches SEL is alike in the measures, a comma list of
                                height width top left bottom right or a CSS length (padding-top, font-size, gap).
                                A difference below PX (default 4) passes and is printed: report it as polish, not as a failure.
                                Hidden elements (display, visibility, a closed details) are left out and counted.
       whole SEL   every element that matches SEL is seen whole: inside the viewport with no sideways scroll (also
                   not behind one inside a box), not cut by its own box or a box around it, not covered at its
                   centre or corners. It may scroll down to look. Elements that are hidden (display, visibility,
                   a closed details) or without a size are left out and counted; if none is shown the step
                   fails. Asked again for 0.6 s only, so a message that is replaced later is still judged
                   as it stood.
                   A part of the element's own labelled control (a box drawn over its checkbox, a radio laid
                   over its text) is no cover, and click, tap and hover go through it as a person's would.
                   An element under a bar that stays in place (a sticky header, a fixed bottom bar, the
                   footer of a sheet that scrolls) is scrolled clear of it first; it fails only if it
                   stays covered. whole counts a layer that paints even when it takes no clicks (pointer-events: none).
SEL is a Playwright selector: css, role=button[name="x"], text=..., add ' >> nth=0' to pick one of several,
       ' >> visible=true' for the shown one where a hidden twin matches too (a menu made for another width).
Results: pass; fail (the page is wrong, or on 'nothing matches' the selector: the row says how far it got and the closest text
or element there; look at the screenshot only when that does not settle it);
script (bad syntax or several matches: fix the case, it says nothing about the page).
'hidden' also holds for a selector that never existed: expect 'visible' before it.
--themes emulates the colour scheme only; a site that stores its theme needs --theme-key too, else dark silently tests light.
A swept route fails when it shows the same text as a made-up route (not found, or a redirect to sign-in).
Exit 0 all pass, 1 some fail, 2 blocked, 3 only script errors. It waits for its turn; 75 means busy, nothing ran: run it again later. Rerun just what failed with --only NAME,NAME: a run with failures prints that line.
"""
import argparse, functools, glob, html, http.server, json, os, re, signal, socket, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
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


class Static(http.server.ThreadingHTTPServer):
    request_queue_size = 128  # a page asks for many files at once; with the default of 5 some are reset, and that reads as a broken page


def until(read, seconds=STEP_MS / 1000):
    end = time.monotonic() + seconds
    while True:
        ok, seen = read()
        if ok or time.monotonic() > end:
            return ok, seen
        time.sleep(0.05)


NO_REASON = 'the JS says no and not why: return [ok, seen], or throw an Error that holds what it saw'
THROWN = re.compile(r'Page\.evaluate: Error: (.*?)(\n\s+at .*)?$', re.S)


def ask(page, script):
    """One answer of an eval or now step: (ok, seen). A pair [ok, seen] and an Error the JS throws both carry what was seen."""
    try:
        try:
            value = page.evaluate(script)
        except Error as error:
            if 'Illegal return statement' not in str(error) and 'await is only valid' not in str(error):
                raise
            value = page.evaluate('(async () => {\n' + script + '\n})()')  # statements that end in a return: run as the body of a function
    except Error as error:
        thrown = THROWN.match(str(error))
        if not thrown:
            raise
        return False, thrown[1]
    if isinstance(value, list) and len(value) == 2 and isinstance(value[0], bool):
        return value[0], value[1]
    return bool(value), value if value else f'{value!r}: {NO_REASON}'


def settle(page, script):
    """An eval step: asked again until it holds or the step time is over. A page that is not ready yet may make the JS fail, so only its last error counts."""
    end = time.monotonic() + STEP_MS / 1000
    while True:
        try:
            ok, seen, broken = *ask(page, script), None
        except Error as error:
            ok, seen, broken = False, '', error
        if ok or time.monotonic() > end:
            if broken:
                raise broken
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


ROLE_NAMES = """elements => elements.slice(0, 8).map(element =>
  (element.getAttribute('aria-label') || element.innerText || element.value || '').trim().replace(/\\s+/g, ' ').slice(0, 30))"""


WORDS = re.compile(r'\w\w+|\d')
TEXT_PART = re.compile(r"""text=(["']?)(?!/)(.+?)\1|.*:(?:has-)?text\((["'])(.+?)\3\)""")
PLAIN_CSS = re.compile(r'[\w.#-]+(\s*[\s>+~]\s*[\w.#-]+)*')
ATTRIBUTE = re.compile(r"""[\w.#-]*\[([\w-]+)[~^$*|]?=(["']?)(.*?)\2\]""")
OPENING_TAG = 'element => element.cloneNode(false).outerHTML.slice(0, 120)'
CLASSES = 'elements => [...new Set(elements.flatMap((element) => [...element.classList]))]'
VALUES = '(elements, name) => [...new Set(elements.map((element) => element.getAttribute(name)))]'


def share(asked, name):
    """The part of the words of ASKED that NAME has too, 0 to 1."""
    words = lambda text: set(re.findall(r'[a-z0-9]+', text.lower()))
    return len(words(asked) & words(name)) / max(1, len(words(asked)))


def alike(asked, there, most=5):
    """Those of THERE that share at least half of the words of ASKED, the closest first."""
    return sorted((name for name in there if share(asked, name) >= 0.5), key=lambda name: (-share(asked, name), len(name)))[:most]


def near(scope, want):
    """The line of text in scope that shares the most words with the text a case asks for."""
    words = lambda text: set(WORDS.findall(text.lower()))
    asked, best = words(want), (0, '')
    for line in dict.fromkeys(line.strip() for line in scope.inner_text().splitlines()):
        share = len(asked & words(line)) / max(1, len(asked))
        if share > best[0] or share and share == best[0] and len(line) < len(best[1]):
            best = (share, line)
    return f'closest text there: {best[1][:80]!r}' if best[0] >= 0.5 else 'no text like it there'


def partly(find, css):
    """For plain css that matches nothing: how far it gets, and the element that lacks one of its classes."""
    steps = re.findall(r'\s*[>+~]?\s*[^\s>+~]+', css)
    for cut in range(len(steps) - 1, -1, -1):
        head, last = ''.join(steps[:cut]), steps[cut]
        found = find(head).count() if cut else 0
        if cut and not found:
            continue
        lead, simples = re.match(r'\s*[>+~]?\s*', last)[0], re.findall(r'[.#]?[\w-]+', last)
        for kept in [simples[:keep] for keep in range(len(simples) - 1, 0, -1)] + [[simple] for simple in simples[1:]]:
            there = find(head + lead + ''.join(kept))
            if re.search(r'[.#]', ''.join(kept)) and there.count():
                lacks = ''.join(simple for simple in simples if simple not in kept)
                return f"{(head + lead + ''.join(kept)).strip()} is there without {lacks}: {there.first.evaluate(OPENING_TAG)}"
        there = find((head + ' ' if cut else '') + '[class]').evaluate_all(CLASSES)
        named = [f"classes like {simple} there: {', '.join(like)}" if (like := alike(simple[1:], there)) else f'no class like {simple} there'
                 for simple in simples if simple.startswith('.') and simple[1:] not in there]
        return '; '.join(([f'{head.strip()} matches {found}, {last.strip()} inside it nothing'] if cut else []) + named)
    return ''


def values(scope, name, asked):
    """For an attribute selector that matches nothing: the values that attribute has there, the closest to the one asked for first."""
    there = scope.locator(f'[{name}]').evaluate_all(VALUES, name)
    if not there:
        return f'nothing there has {name}'
    shown = sorted(there, key=lambda value: -share(asked, value))[:6]
    return f"{name} there: {', '.join(repr(value) for value in shown)}" + (f', {len(there) - len(shown)} more' if len(there) > len(shown) else '')


def reach(page, selector):
    """For a selector that matches nothing: how far its chain gets, the names its role has there, the closest text to a text
    it asks for, the part of plain css that does match with the classes like a class that is nowhere, the values of an attribute."""
    parts = selector.split(' >> ')
    hints, held = [], 0
    try:
        for cut in range(len(parts) - 1, 0, -1):
            found = page.locator(' >> '.join(parts[:cut])).count()
            if found or cut == 1:
                hints.append(f"{' >> '.join(parts[:cut])} matches {found or 'nothing'}" + (f', {parts[cut]} inside it nothing' if found else ''))
                held = cut if found else 0
                break
        named = [(at, role[1]) for at, part in enumerate(parts) if (role := re.match(r'role=(\w+)\[name=', part.strip()))]
        if named:
            at, role = named[-1]
            names = page.locator(' >> '.join(parts[:at] + [f'role={role}'])).evaluate_all(ROLE_NAMES)
            hints.append(f"{role} names there: {', '.join(repr(name) for name in names) or 'none'}")
        before, failing = parts[:held], parts[held].strip()
        text = TEXT_PART.fullmatch(failing)
        if text:
            hints.append(near(page.locator(' >> '.join(before)).first if before else page.locator('body'), text[2] or text[4]))
        elif PLAIN_CSS.fullmatch(failing):
            hints.append(partly(lambda css: page.locator(' >> '.join(before + [css])), failing))
        elif attribute := ATTRIBUTE.fullmatch(failing):
            hints.append(values(page.locator(' >> '.join(before)).first if before else page, attribute[1], attribute[3]))
    except Error:
        pass
    return '; '.join(hint for hint in hints if hint)


def visible(target, count):
    """How many of the elements that match are shown; all of them where the page cannot say."""
    try:
        return target.filter(visible=True).count()
    except Error:
        return count


def one(page, selector):
    """The single element a step acts on; anything else is a mistake in the case or a missing element."""
    target = page.locator(selector)
    try:
        ok, count = until(lambda: ((n := target.count()) > 0, n))
    except Error as error:
        raise CaseError(f'bad selector {selector}: {str(error)[:120]}')
    if not ok:
        raise Missing(f'nothing matches {selector}: {reach(page, selector) or "missing on the page, or a wrong selector"}')
    if count > 1:
        shown = visible(target, count)
        some = 0 < shown < count  # hidden twins, such as a menu for another width: nth=0 may pick one of them
        pick = (' >> visible=true' if some else '') + (' >> nth=0' if shown != 1 else '')
        raise CaseError(f"{count} elements match {selector}{f', {shown} of them shown' if some else ''}; add '{pick}'")
    return target


# The inert attribute makes a control unusable without disabling it; walk up through shadow hosts as well.
INERT_JS = """element => {
  for (let node = element; node; node = node.parentNode || node.host)
    if (node.nodeType === 1 && node.hasAttribute('inert')) return true;
  return false;
}"""


def expect(page, selector, want):
    if want == 'hidden' or want.startswith('count='):
        target = page.locator(selector)
        if want == 'hidden':
            return until(lambda: ((n := target.filter(visible=True).count()) == 0, f'{n} visible'))

        def found():
            n = target.count()
            shown = visible(target, n)
            return n == int(want[6:]), f'{n} found' + (f', {shown} of them shown' if shown != n else '')

        return until(found)
    target = one(page, selector)
    if want == 'visible':
        return until(lambda: (target.is_visible(), 'visible' if target.is_visible() else 'hidden'))
    if want == 'focused':
        return until(lambda: (target.evaluate('e => e === document.activeElement'), page.evaluate('document.activeElement.outerHTML.slice(0, 120)')))
    if want in ('disabled', 'enabled'):
        def state():
            off = target.is_disabled() or target.evaluate(INERT_JS)
            return off == (want == 'disabled'), 'disabled' if off else 'enabled'
        return until(state)
    if want.startswith('text='):
        regex = re.fullmatch(r'/(.+)/(i?)', want[5:])
        try:
            holds = re.compile(regex[1], re.I if regex[2] else 0).search if regex else lambda text: want[5:] in text
        except re.error as error:
            raise CaseError(f'bad regex in {want}: {error}')
        return until(lambda: (bool(holds(text := target.inner_text())), text[:120]))
    if want.startswith('attr:') and '=' in want:
        name, value = want[5:].split('=', 1)
        return until(lambda: ((seen := target.get_attribute(name)) == value, f'{name}={seen}'))
    raise CaseError(f'unknown expectation {want}')


# Shown as a person sees it: a box, no visibility: hidden, not inside a closed <details>. Opacity is left alone.
SHOWN_JS = ('(element.getClientRects().length && (!element.checkVisibility'
            ' || element.checkVisibility({checkVisibilityCSS: true, visibilityProperty: true})))')
SAME_JS = """(elements, names) => elements.map(element => {
  if (!""" + SHOWN_JS + """) return null;
  const box = element.getBoundingClientRect(), style = getComputedStyle(element);
  const shift = {top: scrollY, bottom: scrollY, left: scrollX, right: scrollX};
  return names.map(name => name in shift || name === 'width' || name === 'height'
    ? box[name] + (shift[name] || 0) : parseFloat(style.getPropertyValue(name)));
})"""
SAME_LIMIT = 4


def same(page, selector, measures, limit=SAME_LIMIT):
    """Whether all elements that match are alike in the named measures; a difference below the limit passes."""
    names = [name.strip() for name in measures.split(',') if name.strip()]
    limit = float(limit)
    if not names:
        raise CaseError('same needs measures, e.g. height,top')
    target = page.locator(selector)
    try:
        found, count = until(lambda: ((n := target.count()) > 1, n))
    except Error as error:
        raise CaseError(f'bad selector {selector}: {str(error)[:120]}')
    if not count:
        raise Missing(f'nothing matches {selector}: missing on the page, or a wrong selector')
    if not found:
        raise CaseError(f'1 element matches {selector}; same compares at least 2')
    found = target.evaluate_all(SAME_JS, names)
    rows = [row for row in found if row is not None]
    if not rows:
        return False, f'nothing of {selector} is shown: {len(found)} found, hidden or without a size'
    if len(rows) == 1:
        raise CaseError(f'1 of the {len(found)} elements that match {selector} is shown; same compares at least 2')
    absent = f', {len(found) - len(rows)} more not shown' if len(found) > len(rows) else ''
    seen = []
    worst = 0
    for index, name in enumerate(names):
        values = [row[index] for row in rows]
        if any(value is None or value != value for value in values):
            raise CaseError(f'{name} is no length on {selector}')
        spread = max(values) - min(values)
        worst = max(worst, spread)
        seen.append(f'{name} {min(values):g} to {max(values):g}, differs by {spread:g} px' if spread else f'{name} equal')
    return worst < limit, f"{'; '.join(seen)} (limit {limit:g} px, {len(rows)} elements{absent})"


# The text of a page whose content sits in open shadow roots: the text of body leaves those out.
SHADOW_TEXT_JS = """() => {
  const parts = [], walk = root => {
    for (const element of root.querySelectorAll('*')) if (element.shadowRoot) {
      for (const child of element.shadowRoot.children) if (!/^(STYLE|SCRIPT|TEMPLATE)$/.test(child.tagName)) parts.push(child.innerText || "");
      walk(element.shadowRoot);
    }
  };
  walk(document);
  return parts.join(" ").trim().replace(/\\s+/g, " ");
}"""
WHOLE_MS = 600
# Two elements of one labelled control, such as a styled box drawn over its own checkbox, or a radio laid over its text:
# a click on either works the control, so neither covers the other.
CONTROL_JS = """(a, b) => {
  const label = node => node.closest('label'), labels = node => node.labels ? [...node.labels] : [];
  return (label(a) !== null && label(a) === label(b)) || labels(a).some(l => l.contains(b)) || labels(b).some(l => l.contains(a));
}"""
# What lies at a point, also inside open shadow roots: the page's own answer stops at the host of a shadow root, and the host
# does not `contain` what is in its root, so a button of a web component looked covered by its own component.
HIT_JS = """const at = (x, y) => {
    let top = document.elementFromPoint(x, y);
    for (let depth = 0; top && top.shadowRoot && depth < 20; depth++) {
      const inner = top.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === top || inner.getRootNode() !== top.shadowRoot) break;
      top = inner;
    }
    return top;
  }, holds = (outer, inner) => { for (let node = inner; node; node = node.parentNode || node.host) if (node === outer) return true; return false; };"""
# For a drag: whether the middle of the element is the element; one that lies under a bar that stays in place is scrolled clear first.
CLEAR_JS = """element => {
  """ + HIT_JS + """
  const clear = () => {
    const box = element.getBoundingClientRect();
    const top = at(box.left + box.width / 2, box.top + box.height / 2);
    return !top || holds(element, top) || holds(top, element);
  };
  if (!clear()) element.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'});
  return clear();
}"""
THROUGH_JS = """element => {
  """ + HIT_JS + """
  const box = element.getBoundingClientRect();
  const top = at(box.left + box.width / 2, box.top + box.height / 2);
  return !!top && top !== element && (""" + CONTROL_JS + """)(element, top);
}"""
WHOLE_JS = """elements => elements.map(element => {
  if (!""" + SHOWN_JS + """) return null;
  const control = """ + CONTROL_JS + """;
  """ + HIT_JS + """
  const around = [];
  for (let box = element.parentElement; box; box = box.parentElement) {
    const style = getComputedStyle(box);
    if (/auto|scroll/.test(style.overflowY) && box.scrollHeight > box.clientHeight) {
      const a = element.getBoundingClientRect(), b = box.getBoundingClientRect();
      if (a.top < b.top || a.bottom > b.bottom) box.scrollTop += a.top - b.top - (box.clientHeight - a.height) / 2;
    }
    if (style.overflowX !== 'visible' || style.overflowY !== 'visible') around.push([box, style]);
  }
  let own = element.getBoundingClientRect();
  if (own.top < 0 || own.bottom > innerHeight) {
    scrollBy({top: own.top - (innerHeight - own.height) / 2, behavior: 'instant'});
    own = element.getBoundingClientRect();
  }
  const name = box => box.tagName.toLowerCase() + (box.id ? '#' + box.id : box.classList.length ? '.' + box.classList[0] : '');
  const n = Math.round, why = [], style = getComputedStyle(element);
  if (!own.width || !own.height) return null;
  // What the element shows: its box, and its content where that is let out of the box.
  let left = own.left, right = own.right, top = own.top, bottom = own.bottom;
  if (style.overflowX === 'visible' && style.overflowY === 'visible' && element.childNodes.length) {
    const range = document.createRange();
    range.selectNodeContents(element);
    const content = range.getBoundingClientRect();
    if (content.width && content.height) {
      left = Math.min(left, content.left); right = Math.max(right, content.right);
      top = Math.min(top, content.top); bottom = Math.max(bottom, content.bottom);
    }
  }
  if (left < -1 || right > innerWidth + 1) why.push(`spans ${n(left)} to ${n(right)} of a viewport ${innerWidth} wide`);
  if (/hidden|clip/.test(style.overflowX) && element.scrollWidth > element.clientWidth + 1)
    why.push(`its content is ${element.scrollWidth} wide in a box of ${element.clientWidth} that hides the rest`);
  if (/hidden|clip/.test(style.overflowY) && element.scrollHeight > element.clientHeight + 1)
    why.push(`its content is ${element.scrollHeight} high in a box of ${element.clientHeight} that hides the rest`);
  for (const [box, boxStyle] of around) {
    const b = box.getBoundingClientRect();
    if (boxStyle.overflowX !== 'visible' && (left < b.left - 1 || right > b.right + 1))
      why.push(`spans ${n(left)} to ${n(right)} inside ${name(box)}, which shows ${n(b.left)} to ${n(b.right)}` +
        (/auto|scroll/.test(boxStyle.overflowX) ? ' and scrolls sideways' : ' and hides the rest'));
    if (/hidden|clip/.test(boxStyle.overflowY) && (top < b.top - 1 || bottom > b.bottom + 1))
      why.push(`spans ${n(top)} to ${n(bottom)} from the top inside ${name(box)}, which shows ${n(b.top)} to ${n(b.bottom)} and hides the rest`);
  }
  if (!why.length && style.pointerEvents !== 'none') {
    const paint = layer => {
      let seen = 1;  // up through shadow roots as `holds` goes; a root and the document have no style
      for (let up = layer; up; up = up.parentNode || up.host) if (up.nodeType === 1) seen *= parseFloat(getComputedStyle(up).opacity) || 0;
      if (seen < 0.5) return false;
      if (/^(IMG|CANVAS|VIDEO|SVG)$/i.test(layer.tagName)) return true;
      const s = getComputedStyle(layer);
      if (s.backgroundImage && s.backgroundImage !== 'none') return true;
      const colour = s.backgroundColor || '';
      const list = colour.match(/^rgba?\\(([^)]+)\\)$/), slash = colour.match(/\\/\\s*([\\d.]+)(%?)\\s*\\)$/);  // oklch(l c h / a), color(srgb r g b / a)
      const parts = list ? list[1].split(/[\\s,\\/]+/).filter(Boolean) : [];
      const alpha = list ? (parts.length > 3 ? parseFloat(parts[3]) : 1) : slash ? parseFloat(slash[1]) / (slash[2] ? 100 : 1) : colour ? 1 : 0;
      return alpha * seen >= 0.5;
    };
    let every = null;
    const layers = () => {
      if (!every) {
        every = [];
        const walk = root => {
          for (const node of root.querySelectorAll('*')) {
            every.push(node);
            if (node.shadowRoot) walk(node.shadowRoot);
          }
        };
        walk(document);
      }
      return every;
    };
    // A layer with pointer-events: none is skipped by elementFromPoint, so let the browser hit-test it by making it clickable for a moment.
    const painted = (px, py) => {
      for (const layer of layers()) {
        if (holds(element, layer) || holds(layer, element) || control(element, layer)) continue;
        if (getComputedStyle(layer).pointerEvents !== 'none') continue;
        const box = layer.getBoundingClientRect();
        if (!box.width || !box.height || px < box.left || px > box.right || py < box.top || py > box.bottom) continue;
        if (!paint(layer)) continue;
        const value = layer.style.getPropertyValue('pointer-events'), priority = layer.style.getPropertyPriority('pointer-events');
        const had = layer.hasAttribute('style');
        layer.style.setProperty('pointer-events', 'auto', 'important');
        let top;
        try {
          top = at(px, py);
        } finally {
          if (value) layer.style.setProperty('pointer-events', value, priority);
          else {
            layer.style.removeProperty('pointer-events');
            if (!had && layer.getAttribute('style') === '') layer.removeAttribute('style');
          }
        }
        if (top && holds(layer, top)) return layer;
      }
      return null;
    };
    const cover = () => {
      const x = [Math.max(own.left, 0) + 2, (Math.max(own.left, 0) + Math.min(own.right, innerWidth)) / 2, Math.min(own.right, innerWidth) - 2];
      const y = [Math.max(own.top, 0) + 2, (Math.max(own.top, 0) + Math.min(own.bottom, innerHeight)) / 2, Math.min(own.bottom, innerHeight) - 2];
      for (const [px, py] of [[x[1], y[1]], [x[0], y[0]], [x[2], y[0]], [x[0], y[2]], [x[2], y[2]]]) {
        const top = at(px, py);
        if (top && !holds(element, top) && !holds(top, element) && !control(element, top)) return `covered at ${n(px)}, ${n(py)} by ${name(top)}`;
        const layer = painted(px, py);
        if (layer) return `covered at ${n(px)}, ${n(py)} by ${name(layer)}`;
      }
      return '';
    };
    let covered = cover();
    if (covered) {  // under a bar that stays in place? A person scrolls the element clear of it; only what stays covered counts.
      const before = [scrollY, ...around.map(([box]) => box.scrollTop)];
      for (const [box, boxStyle] of around) {
        if (/auto|scroll/.test(boxStyle.overflowY) && box.scrollHeight > box.clientHeight) {
          const a = element.getBoundingClientRect(), b = box.getBoundingClientRect();
          box.scrollBy({top: a.top - b.top - (box.clientHeight - a.height) / 2, behavior: 'instant'});
        }
      }
      own = element.getBoundingClientRect();
      scrollBy({top: own.top - (innerHeight - own.height) / 2, behavior: 'instant'});
      if (scrollY !== before[0] || around.some(([box], at) => box.scrollTop !== before[at + 1])) {
        own = element.getBoundingClientRect();
        covered = cover();
      }
    }
    if (covered) why.push(covered);
  }
  const label = (element.innerText || element.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ').slice(0, 30);
  return why.length ? `${name(element)}${label ? ' "' + label + '"' : ''}: ${why.join('; ')}` : '';
})"""


def whole(page, selector):
    """Whether every element that matches is seen whole: inside the viewport without a sideways scroll, not cut, not covered."""
    target = page.locator(selector)
    try:
        found, count = until(lambda: ((n := target.count()) > 0, n))
    except Error as error:
        raise CaseError(f'bad selector {selector}: {str(error)[:120]}')
    if not found:
        raise Missing(f'nothing matches {selector}: missing on the page, or a wrong selector')

    def look():
        found = target.evaluate_all(WHOLE_JS)
        shown = [fault for fault in found if fault is not None]
        if not shown:
            return False, f'nothing of {selector} is shown: {len(found)} found, hidden or without a size'
        faults = [fault for fault in shown if fault]
        if not faults:
            absent = f', {len(found) - len(shown)} more not shown' if len(found) > len(shown) else ''
            return True, f'{len(shown)} seen whole{absent}'
        more = f' | and {len(faults) - 3} more' if len(faults) > 3 else ''
        return False, ' | '.join(faults[:3]) + more

    return until(look, WHOLE_MS / 1000)


def stuck(error):
    """Why an action timed out on an element that is there: its last state in Playwright's call log, and the element."""
    states = re.findall(r'element is (not \w+|outside of the viewport)', str(error))
    if not states:
        return ''
    element = re.search(r'locator resolved to (<[^\n]*)', str(error))
    return f'the element cannot be used, it is {states[-1]}' + (f': {element[1][:140]}' if element else '')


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
                if blocker and target.evaluate(THROUGH_JS):
                    getattr(target, verb)(timeout=STEP_MS, force=True)  # where a person's pointer is: on the part of the control that lies on top
                    return True, 'through a part of its own labelled control'
                return False, blocker[0][:200] if blocker else stuck(error) or f'the element cannot be used: {str(error)[:150]}'
        elif verb == 'press':
            page.keyboard.press(args[0])
        elif verb == 'fill':
            one(page, args[0]).fill(args[1], timeout=STEP_MS)
        elif verb == 'select':
            target = one(page, args[0])
            try:
                target.select_option(args[1], timeout=STEP_MS)
            except Error as error:
                return False, f'{args[0]} has no option {args[1]}, or it is no <select>: {str(error)[:120]}'
        elif verb == 'scroll':
            one(page, args[0]).scroll_into_view_if_needed(timeout=STEP_MS)
        elif verb == 'drag':
            target = one(page, args[0])
            target.scroll_into_view_if_needed(timeout=STEP_MS)
            if not target.evaluate(CLEAR_JS):
                return False, 'the middle of the element lies under something else, a drag would take that'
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
            return settle(page, args[0])
        elif verb == 'now':
            return ask(page, args[0])
        elif verb == 'same':
            return same(page, *args[:3])
        elif verb == 'whole':
            return whole(page, args[0])
        else:
            raise CaseError(f'unknown step {verb}')
        return True, ''
    except (IndexError, ValueError, TypeError) as error:
        raise CaseError(f'malformed step: {error}')
    except Missing as error:
        return False, error
    except Error as error:
        state = stuck(error)
        if state:
            return False, state
        raise CaseError(str(error)[:200])


SHEET = ('<!doctype html><meta charset="utf-8"><style>body{margin:0;padding:10px;background:#888;font:12px/1.4 sans-serif;display:flex;flex-wrap:wrap;'
         'gap:10px;align-items:flex-start}figure{margin:0;background:#fff}figcaption{padding:2px 6px;background:#222;color:#fff}'
         'img{display:block;max-height:520px;object-fit:cover;object-position:top}</style>')


def sheets(shots, per=12):
    """The pages a sweep saved, (label, width, file), as small pictures side by side, PER to a sheet: [(file name, markup)]. One page needs no sheet."""
    if len(shots) < 2:
        return []
    parts = [shots[i:i + per] for i in range(0, len(shots), per)]
    figure = '<figure><figcaption>{}</figcaption><img src="{}"{}></figure>'
    drawn = lambda width: f' width="{160 + min(width, 1440) // 6}"' if width else ''  # a picture of unknown width is sized on the page, see SIZED
    return [(f'sheet-{n}.jpg' if len(parts) > 1 else 'sheet.jpg',
             SHEET + ''.join(figure.format(html.escape(label), html.escape(path.as_uri()), drawn(width)) for label, width, path in part))
            for n, part in enumerate(parts, 1)]


SIZED = """() => {
  const all = [...document.images];
  for (const image of all) if (!image.getAttribute('width')) image.width = Math.max(180, Math.min(400, Math.round(image.naturalWidth / 4)));
  return all.filter((image) => !image.naturalWidth).length;
}"""


def draw(browser, out, shots):
    """Saves SHOTS side by side, twelve to a picture, so a look at all of them costs one picture: the files made."""
    made = []
    for name, markup in sheets(shots):
        source = out / (name[:-4] + '.html')
        source.write_text(markup)
        page = browser.new_page(viewport={'width': 1600, 'height': 600})
        try:
            page.goto(source.as_uri())
            empty = page.evaluate(SIZED)
            page.screenshot(path=out / name, full_page=True, type='jpeg', quality=60)
            made.append(f'{out / name}' + (f' ({empty} of its pictures did not load)' if empty else ''))
        finally:
            page.close()
            source.unlink()
    return made


def pictures(folder):
    """The pictures of a folder in name order, sheets made earlier left out: (label, None, file)."""
    return [(path.name, None, path.resolve()) for path in sorted(folder.glob('*'))
            if path.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp') and not path.name.startswith('sheet')]


def launch(playwright):
    try:
        return playwright.chromium.launch(channel='chrome')
    except Error:
        try:
            return playwright.chromium.launch()
        except Error as error:
            raise Blocked(f'no browser starts: {str(error)[:200]}')


class Checker:
    def __init__(self, browser, base, args, out):
        self.browser, self.base, self.args, self.out, self.rows = browser, base, args, out, []
        self.unknown, self.pages, self.checked, self.shots = {}, {}, set(), []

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
            served = self.args.serve
            if served and (served / path.split('?')[0].lstrip('/')).is_file():
                return None  # a file of the served folder is itself; only a missing path falls back to index.html
            probe = '/no-such-page-ui-check'
        else:
            return None
        if probe not in self.unknown:
            context, page, _ = self.open(probe, 1280, 'light')
            self.unknown[probe] = self.text(page, probe)
            context.close()
        return self.unknown[probe]

    def shot(self, page, name):
        path = self.out / (re.sub(r'[^\w.-]+', '-', name).strip('-') + '.png')
        page.screenshot(path=path, full_page=True)
        return path

    def sweep(self, route, width, theme):
        try:
            context, page, log = self.open(route, width, theme)
        except Error as error:
            return self.add(route, width, theme, 'page opens', False, error)
        try:
            text = page.locator('body').inner_text().strip() or page.evaluate(SHADOW_TEXT_JS)
            self.add(route, width, theme, 'page renders', bool(text), text[:80] or 'no text in body and none in a shadow root')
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
            self.shots.append((f'{route} {width} {theme}', width, self.shot(page, f'{route}-{width}-{theme}')))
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
                if parts[0] in ('expect', 'eval', 'now', 'same', 'whole') or not ok:
                    self.add(name, width, theme, label, ok, seen)
                if not ok:
                    break
            self.shot(page, f'case-{name}-{width}-{theme}')
            self.add(name, width, theme, 'no console error', not log, ' ; '.join(log[:3]))
        except Error as error:
            self.add(name, width, theme, 'page can be checked', False, error)
        finally:
            context.close()


def narrowed(rows, only, ran, total):
    """Lines about running a part of the set: the names that failed, ready for --only, and how much of the set a part was."""
    failed = list(dict.fromkeys(line.split(' | ', 1)[0] for verdict, line in rows if verdict != 'pass'))
    lines = []
    if failed and len(failed) < len(set(ran)) and not any(',' in name for name in failed):
        lines.append(f"again, only what failed: --only {','.join(failed)}")
    if only and len(ran) < total:
        lines.append(f'only {len(ran)} of {total} checks ran: this says nothing about the rest')
    return lines


def load_cases(path):
    try:
        cases = json.loads(Path(path).read_text())
        assert isinstance(cases, list) and cases, 'a non-empty list is needed'
        for case in cases:
            assert {'name', 'route', 'steps'} <= set(case), 'each case needs name, route and steps'
            assert any(s[0] in ('expect', 'eval', 'now', 'same', 'whole') for s in case['steps']), f"{case['name']} expects nothing, so it proves nothing"
        return cases
    except (OSError, ValueError, AssertionError, TypeError, IndexError) as error:
        raise Blocked(f'cases: {error}')


def listed(text):
    return [part.strip() for part in text.split(',') if part.strip()]


def job_name(job):
    return job[1] if job[0] == 'sweep' else job[1]['name']


def plan(args):
    """All jobs of this call and the ones to run. A fault of the call itself is Blocked: it needs no server and no browser to see."""
    if args.sheet:
        if len(pictures(args.sheet)) < 2:
            raise Blocked(f'fewer than two pictures in {args.sheet}')
        return [], []
    cases, only = load_cases(args.cases) if args.cases else [], listed(args.only)
    try:
        every = [('sweep', r, int(w), t) for r in listed(args.routes) for w in listed(args.widths) for t in listed(args.themes)]
        every += [('case', c, int(w), listed(args.themes)[0]) for c in cases for w in listed(args.case_widths)]
    except (ValueError, IndexError) as error:
        raise Blocked(f'--widths, --case-widths and --themes are comma lists, widths in whole pixels: {error}')
    jobs = [job for job in every if not only or job_name(job) in only]
    if not jobs:
        raise Blocked('nothing to check: give --routes or --cases, and names that exist to --only')
    if args.serve and not (args.serve / 'index.html').exists():
        raise Blocked(f'no index.html in {args.serve}')
    return every, jobs


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--url'); source.add_argument('--start'); source.add_argument('--serve', type=Path); source.add_argument('--sheet', type=Path)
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
    try:
        every, jobs = plan(args)  # before the wait for memory: a call that cannot run says so at once
    except Blocked as error:
        print(f'blocked | {error}')
        return 2
    gate = Path(__file__).resolve().with_name('heavy')
    if gate.exists() and not os.environ.get('HEAVY_HELD'):  # waits until there is memory for a browser
        os.environ.setdefault('HEAVY_NAME', 'ui-check')
        os.execv(sys.executable, [sys.executable, str(gate), sys.executable, *sys.argv])
    out = args.out or Path(tempfile.mkdtemp(prefix='ui-check-'))
    out.mkdir(parents=True, exist_ok=True)
    began, process, server, checker, missed = time.monotonic(), None, None, None, []
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so the server is stopped too
    try:
        if args.sheet:
            shots = pictures(args.sheet)
            with sync_playwright() as playwright:
                browser = launch(playwright)
                try:
                    made = draw(browser, out, shots)
                except Error as error:
                    raise Blocked(f'no sheet: {str(error)[:200]}')
                finally:
                    browser.close()
            print(f"all {len(shots)} pictures side by side: {', '.join(made)}")
            return 0
        if args.start:
            process, base = start(args.start, args.cwd, out / 'server.log')
        elif args.serve:
            server = Static(('127.0.0.1', 0), functools.partial(Quiet, directory=str(args.serve)))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f'http://127.0.0.1:{server.server_port}'
        else:
            base = args.url.rstrip('/')
            if not answers(base + '/'):
                raise Blocked(f'nothing answers at {base}')
        with sync_playwright() as playwright:
            browser = launch(playwright)
            checker = Checker(browser, base, args, out)
            for kind, what, width, theme in jobs:
                if time.monotonic() - began > args.limit:
                    missed.append(f"{job_name((kind, what))} {width} {theme}")
                    continue
                getattr(checker, kind)(what, width, theme)
            try:
                sheet = draw(browser, out, checker.shots)
            except Error as error:
                sheet = [f'not made, {str(error)[:160]}']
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
    if sheet:
        print(f"all {len(checker.shots)} pages side by side: {', '.join(sheet)}")
    if missed:
        print(f'not run, time limit: {", ".join(missed[:20])}')
    for line in narrowed(checker.rows, listed(args.only), [job_name(job) for job in jobs], len(every)):
        print(line)
    count = lambda verdict: sum(v == verdict for v, _ in checker.rows)
    print(f"{count('pass')} pass, {count('fail')} fail, {count('script')} script, {len(missed)} not run, {time.monotonic() - began:.0f} s | {out}/results.txt")
    return 1 if count('fail') else 3 if count('script') or missed else 0


if __name__ == '__main__':
    sys.exit(main())
