'use strict'
// resources/relinfer is a copy of robo-data-catalog's relinfer/ (relationship inference: its one home)
// taken at the commit pinned in resources/relinfer/UPSTREAM.json. This fails when the copy drifted:
//   1. a listed file is missing or its sha256 is not the recorded one (an edit made here)
//   2. a .py file sits in resources/relinfer that the catalog commit does not have
//   3. when the catalog checkout is at hand (RELINFER_SRC, default /Users/uengine/ontologic/robo-data-catalog)
//      and knows the commit: a file differs from `git show <commit>:relinfer/<file>` (a manifest edited by
//      hand). Without the checkout (CI) this step is skipped with a note; RELINFER_REQUIRE_SOURCE=1 fails instead.
//
//   node scripts/check-relinfer.js                   # check (exit 1 on drift) — run by the build and the tests
//   node scripts/check-relinfer.js --write <commit> <repository> <file>...   # used by scripts/sync-relinfer.sh
const crypto = require('crypto')
const fs = require('fs')
const path = require('path')
const { execFileSync } = require('child_process')

const ROOT = path.join(__dirname, '..')
const DIR = path.join(ROOT, 'resources', 'relinfer')
const MANIFEST = path.join(DIR, 'UPSTREAM.json')
const DEFAULT_SRC = '/Users/uengine/ontologic/robo-data-catalog'
const UPSTREAM_PATH = 'relinfer'

const sha256 = (buf) => crypto.createHash('sha256').update(buf).digest('hex')

function gitShow(src, commit, file) {
  return execFileSync('git', ['-C', src, 'show', `${commit}:${UPSTREAM_PATH}/${file}`], { maxBuffer: 64 << 20 })
}

function sourceAt(src, commit) {
  if (!src || !fs.existsSync(src)) return false
  try {
    execFileSync('git', ['-C', src, 'cat-file', '-e', `${commit}^{commit}`], { stdio: 'ignore' })
    return true
  } catch { return false }
}

// problems (strings) and notes; empty problems = the copy is the pinned commit's
function check({ src = process.env.RELINFER_SRC || DEFAULT_SRC, requireSource = process.env.RELINFER_REQUIRE_SOURCE === '1' } = {}) {
  const problems = []
  const notes = []
  if (!fs.existsSync(MANIFEST)) return { problems: [`${path.relative(ROOT, MANIFEST)} is missing: run scripts/sync-relinfer.sh <commit>`], notes }
  const m = JSON.parse(fs.readFileSync(MANIFEST, 'utf8'))
  const files = m.files || {}
  for (const [file, want] of Object.entries(files)) {
    const p = path.join(DIR, file)
    if (!fs.existsSync(p)) { problems.push(`${file}: missing (pinned ${m.commit.slice(0, 7)})`); continue }
    const got = sha256(fs.readFileSync(p))
    if (got !== want) problems.push(`${file}: differs from robo-data-catalog ${m.commit.slice(0, 7)} — change it there and run scripts/sync-relinfer.sh`)
  }
  for (const f of fs.readdirSync(DIR)) {
    if (f.endsWith('.py') && !(f in files)) problems.push(`${f}: not in robo-data-catalog ${m.commit.slice(0, 7)} (resources/relinfer holds the catalog's files only)`)
  }
  if (sourceAt(src, m.commit)) {
    for (const [file, want] of Object.entries(files)) {
      let up
      try { up = gitShow(src, m.commit, file) } catch { problems.push(`${file}: not in ${m.commit.slice(0, 7)}:${UPSTREAM_PATH}/ of ${src}`); continue }
      if (sha256(up) !== want) problems.push(`${file}: UPSTREAM.json does not match ${m.commit.slice(0, 7)}:${UPSTREAM_PATH}/${file}`)
    }
    notes.push(`compared with ${src} @ ${m.commit.slice(0, 7)}`)
  } else if (requireSource) {
    problems.push(`robo-data-catalog commit ${m.commit.slice(0, 7)} not found in ${src} (RELINFER_REQUIRE_SOURCE=1)`)
  } else {
    notes.push(`robo-data-catalog checkout with ${m.commit.slice(0, 7)} not at hand (${src}): checked the recorded hashes only`)
  }
  return { problems, notes, manifest: m }
}

function write(commit, repository, files) {
  const m = {
    note: "A copy of robo-data-catalog's relinfer/ — do not edit here. Change it in robo-data-catalog, then: bash scripts/sync-relinfer.sh <commit>",
    repository,
    path: UPSTREAM_PATH,
    commit,
    files: Object.fromEntries(files.map((f) => [f, sha256(fs.readFileSync(path.join(DIR, f)))])),
  }
  fs.writeFileSync(MANIFEST, JSON.stringify(m, null, 2) + '\n')
  return m
}

module.exports = { check, write, MANIFEST, DIR }

if (require.main === module) {
  const args = process.argv.slice(2)
  if (args[0] === '--write') {
    const [, commit, repository, ...files] = args
    const m = write(commit, repository, files)
    console.log(`resources/relinfer <- ${m.repository} ${m.path}/ @ ${m.commit.slice(0, 7)} (${files.length} files)`)
  } else {
    const { problems, notes } = check()
    for (const n of notes) console.log(`relinfer: ${n}`)
    if (problems.length) {
      for (const p of problems) console.error(`relinfer: ${p}`)
      process.exit(1)
    }
    console.log('relinfer: resources/relinfer is the pinned robo-data-catalog copy')
  }
}
