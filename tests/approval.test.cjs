// How the approval prompt shows a sender's command, and what counts as approved.
const test = require('node:test'), assert = require('node:assert/strict')
const L = require('../NotificationLogic.js')
const LRM = '‎'
const lines = argv => L.commandDisplay(argv).text.split('\n').map(line => { assert.equal(line[0], LRM); return line.slice(1) })

test('each argument is one quoted line, so the boundaries are plain', () => {
  assert.deepEqual(lines(['omarchy-shell', '-q', 'foamy.zendesk', 'show', '4821']), ['"omarchy-shell"', '"-q"', '"foamy.zendesk"', '"show"', '"4821"'])
  // Spaces, an empty argument and quotes cannot merge or split arguments.
  assert.deepEqual(lines(['mpv', '/tmp/a b.mp4', '', 'say "hi" \\ there']), ['"mpv"', '"/tmp/a\\u{20}b.mp4"', '""', '"say\\u{20}\\"hi\\"\\u{20}\\\\\\u{20}there"'])
  // A line break inside an argument cannot fake a second argument.
  assert.deepEqual(lines(['sh', 'x"\n"rm']), ['"sh"', '"x\\"\\n\\"rm"'])
  // Letters outside ASCII, also right-to-left ones, are codes.
  assert.deepEqual(lines(['xdg-open', '/home/åse/مر.png']), ['"xdg-open"', '"/home/\\u{E5}se/\\u{645}\\u{631}.png"'])
})

test('control, invisible, direction-changing and private-use characters are shown as escapes', () => {
  const table = [
    ['‮', 'U+202E right-to-left override'], ['⁦', 'U+2066 left-to-right isolate'], ['⁩', 'U+2069 pop isolate'],
    ['‏', 'U+200F right-to-left mark'], ['؜', 'U+061C Arabic letter mark'], ['​', 'U+200B zero width space'],
    ['‍', 'U+200D zero width joiner'], ['⁠', 'U+2060 word joiner'], ['﻿', 'U+FEFF byte order mark'],
    ['­', 'U+00AD soft hyphen'], [' ', 'U+00A0 no-break space'], ['　', 'U+3000 ideographic space'],
    ['\u001b', 'U+001B escape'], ['\u007f', 'U+007F delete'], ['\u0085', 'U+0085 next line'], [' ', 'U+2028 line separator'],
    ['́', 'U+0301 combining acute accent'], ['️', 'U+FE0F variation selector'], ['', 'U+E000 private use'],
    ['\u{e0041}', 'U+E0041 tag letter'], ['\u{f0000}', 'U+F0000 private use plane'], ['\ud800', 'U+D800 lone surrogate'],
  ]
  for (const [ch, name] of table) {
    const [, shown] = lines(['p', 'a' + ch + 'b'])
    const code = ch.codePointAt(0).toString(16).toUpperCase()
    assert.equal(shown, '"a\\u{' + code + '}b"', name)
  }
  assert.deepEqual(lines(['p', '\t\r']), ['"p"', '"\\t\\r"'])
  // A literal backslash-u text is not mistaken for an escape.
  assert.deepEqual(lines(['p', '\\u{202E}']), ['"p"', '"\\\\u{202E}"'])
  // An astral character is one code.
  assert.deepEqual(lines(['p', '😀']), ['"p"', '"\\u{1F600}"'])
})

// Shown as itself only when it is printable ASCII: letters of other scripts
// draw like Latin ones in the prompt's font, so two commands could look alike.
test('every character outside printable ASCII is a code, so look-alike letters differ', () => {
  // Latin A and Cyrillic A (U+0410), Latin o and Greek omicron (U+03BF): the same glyphs.
  assert.notDeepEqual(lines(['A']), lines(['\u0410']))
  assert.deepEqual(lines(['\u0410', 'f\u03BFo']), ['"\\u{410}"', '"f\\u{3BF}o"'])
  for (const ch of ['\u00e5', '\u00a1', '\u0410', '\u0645', '\u0E01', '\u4E00', '\uAC00', '\u{1D173}', '\u2800', '\u{1F3FB}', '\u{10FFFF}', '\u0378', '\u20AC', '\u2192']) {
    const [, shown] = lines(['p', 'a' + ch + 'b'])
    assert.equal(shown, '"a\\u{' + ch.codePointAt(0).toString(16).toUpperCase() + '}b"', ch)
  }
  // Sixteen stacked marks are sixteen codes on the argument's own line.
  assert.equal(lines(['p', 'x' + '\u0E47'.repeat(16)])[1], '"x' + '\\u{E47}'.repeat(16) + '"')
  // Printable ASCII shows as itself, except the quote and backslash (escaped).
  let ascii = ''
  for (let code = 0x21; code <= 0x7e; code++) ascii += String.fromCharCode(code)
  assert.deepEqual(lines([ascii]), ['"' + ascii.replace(/[\\"]/g, '\\$&') + '"'])
})

test('a command longer than the display limit cannot be approved', () => {
  const limit = L.COMMAND_DISPLAY_LIMIT
  // "p" plus one argument: 3 + (2 + n) characters with the quotes.
  assert.equal(L.commandDisplay(['p', 'x'.repeat(limit - 5)]).fits, true)
  assert.equal(L.commandDisplay(['p', 'x'.repeat(limit - 4)]).fits, false)
  // Escapes count as what is shown.
  assert.equal(L.commandDisplay(['p', '​'.repeat(Math.ceil(limit / 8))]).fits, false)
})

test('approval compares the argv exactly, element by element', () => {
  const approved = [['omarchy-shell', 'show', '1']]
  assert.equal(L.commandApproved(approved, ['omarchy-shell', 'show', '1']), true)
  for (const other of [['omarchy-shell', 'show'], ['omarchy-shell', 'show', '1', ''], ['omarchy-shell', 'show 1'], ['omarchy-shell', 'show', '1 '], ['Omarchy-shell', 'show', '1'], ['omarchy-shell', 'show', 1]])
    assert.equal(L.commandApproved(approved, other), false, JSON.stringify(other))
})

test('the helper reply is checked before anything counts as approved', () => {
  assert.deepEqual(L.parseApprovals('{"commands":[["a","b"],["c"]]}'), { commands: [['a', 'b'], ['c']], presets: [], removed: [], allowed: false })
  assert.deepEqual(L.parseApprovals('{"commands":[],"presets":[["omarchy-menu-keybindings"]],"removedPresets":[["omarchy","menu"]],"allowed":true}'),
    { commands: [], presets: [['omarchy-menu-keybindings']], removed: [['omarchy', 'menu']], allowed: true })
  // Only true allows.
  for (const allowed of ['true', 1, null]) assert.equal(L.parseApprovals(JSON.stringify({ commands: [], allowed })).allowed, false, String(allowed))
  for (const bad of ['', 'nope', '[]', '{"commands":{}}', '{"commands":[["-x"]]}', '{"commands":[[]]}', '{"commands":[["a",1]]}', '{"commands":["a"]}',
    '{"commands":[],"presets":{}}', '{"commands":[],"presets":[["-x"]]}', '{"commands":[],"presets":["omarchy-update"]}',
    '{"commands":[],"removedPresets":{}}', '{"commands":[],"removedPresets":[["-x"]]}',
    JSON.stringify({ commands: Array.from({ length: 101 }, (_, i) => ['p' + i]) })])
    assert.equal(L.parseApprovals(bad), null, bad)
})

test('the prompt is bound to everything the card draws', () => {
  const row = { app: 'Mail', summary: 'Hi', body: 'x', execArgv: '["a"]', execActions: '', actionsJson: '[]', urgency: 1 }
  assert.equal(L.popupFingerprint(row), L.popupFingerprint({ ...row, key: '1-1', keys: ['1-1'], favicon: 'x' }))
  for (const role of L.popupRoles()) assert.notEqual(L.popupFingerprint({ ...row, [role]: 'changed' }), L.popupFingerprint(row), role)
})

test('a quote look-alike or a run of spaces cannot make one argument look like two', () => {
  // Reproduced: this one argument drew like ["bash","-c","true","; rm -rf ~"].
  const shown = lines(['bash', '-c', 'true″' + ' '.repeat(120) + '″; rm -rf ~'])
  assert.deepEqual(shown, ['"bash"', '"-c"', '"true\\u{2033}\\u{20×120}\\u{2033};\\u{20}rm\\u{20}-rf\\u{20}~"'])
  for (const quote of [0x2033, 0x201c, 0x201d, 0x201e, 0x201f, 0x2036, 0x3003, 0x301d, 0x301e, 0x301f, 0xff02, 0x275d, 0x275e, 0x5f4])
    assert.equal(lines(['a' + String.fromCodePoint(quote) + 'b'])[0], '"a\\u{' + quote.toString(16).toUpperCase() + '}b"', quote.toString(16))
  // Every space is an escape, also a single one at a line wrap; two or more say how many.
  assert.deepEqual(lines(['a b', 'a  b', ' ', '  ']), ['"a\\u{20}b"', '"a\\u{20×2}b"', '"\\u{20}"', '"\\u{20×2}"'])
  // A sender's own text "\u{20}" keeps its backslash doubled: it never shows as a space.
  assert.deepEqual(lines(['a\\u{20}b', 'a b']), ['"a\\\\u{20}b"', '"a\\u{20}b"'])
  assert.notEqual(lines(['a\\u{20}b'])[0], lines(['a b'])[0])
  // U+2423 is one more character outside ASCII.
  assert.deepEqual(lines(['a␣b']), ['"a\\u{2423}b"'])
  // Reproduced: at a wrap column a plain space drew like no space at all.
  const path = '/home/u/.cache/' + 'x'.repeat(27)
  assert.notDeepEqual(lines(['rm', '-rf', path + ' /home/u']), lines(['rm', '-rf', path + '/home/u']))
  assert.equal(lines(['rm', '-rf', path + ' /home/u'])[2], '"' + path + '\\u{20}/home/u"')
  // A sender cannot write the escape itself: its backslash is doubled.
  // Nor its "×": a sender's own one is a code.
  assert.deepEqual(lines(['\\u{20×9}']), ['"\\\\u{20\\u{D7}9}"'])
})

test('U+055F, which draws with no width of its own, is escaped', () => {
  assert.deepEqual(lines(['a' + '\u055F'.repeat(16) + 'b']), ['"a' + '\\u{55F}'.repeat(16) + 'b"'])
})
