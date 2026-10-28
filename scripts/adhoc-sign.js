// electron-builder afterPack: sign the whole .app ad hoc (macOS only).
//
// With mac.identity: null electron-builder signs nothing, so the bundle keeps only the
// linker's signature on the Electron executable, with no sealed resources. A downloaded
// (quarantined) arm64 copy then fails Gatekeeper as 「손상되었기 때문에 열 수 없습니다」 and
// cannot be opened at all. With a valid ad-hoc signature it is an unidentified developer's
// app instead: 시스템 설정 › 개인정보 보호 및 보안 › 그래도 열기 lets it run.
// Runs before the dmg/zip targets are built, so both carry the signed app.
'use strict'
const path = require('path')
const { execFileSync } = require('child_process')

exports.default = async function adhocSign(context) {
  if (context.electronPlatformName !== 'darwin') return
  const app = path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`)
  execFileSync('codesign', ['--force', '--deep', '--sign', '-', app], { stdio: 'inherit' })
  execFileSync('codesign', ['--verify', '--deep', '--strict', app], { stdio: 'inherit' })
}
