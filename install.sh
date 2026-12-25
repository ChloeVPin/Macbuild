#!/bin/bash
# The complete installer is parsed before any commands run when piped to bash.
set -euo pipefail

fetch() {
  /usr/bin/curl -q -fsSL --proto '=https' --proto-redir '=https' --retry 3 \
    --connect-timeout 10 --max-time 90 --max-filesize 4000000 "$1" -o "$2"
}

install_macbuild() {
  [[ "$(/usr/bin/uname -s)" == Darwin ]] || { echo 'Macbuild requires macOS.' >&2; exit 1; }
  [[ $EUID != 0 ]] || { echo 'Run the installer as your normal user without sudo.' >&2; exit 1; }
  local channel=https://github.com/ChloeVPin/Macbuild/releases
  local version digest actual
  temp=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/macbuild-install.XXXXXXXX")
  trap '/bin/rm -rf -- "$temp"' EXIT
  echo 'Checking the latest signed Macbuild release…'
  fetch "$channel/latest/download/latest.json" "$temp/latest.json"
  version=$(/usr/bin/plutil -extract version raw "$temp/latest.json")
  digest=$(/usr/bin/plutil -extract sha256 raw "$temp/latest.json")
  if ! [[ "$version" =~ ^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ && "$digest" =~ ^[a-f0-9]{64}$ ]]; then
    echo 'Invalid release metadata.' >&2
    exit 1
  fi
  /usr/bin/plutil -extract signature raw "$temp/latest.json" | /usr/bin/base64 -D > "$temp/signature"
  /bin/cat > "$temp/public" <<'KEY'
-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAvfPfTOfLzRctEeoCiKr+
AyUgpW4DiWRk5KDMawvvJlTQ1sZBDAw6JeNt6us8OICRvvu4upx04C7i2VypARkJ
1+qNKrNZG5/l49VlmKiSjsXCXelOtuzKJCjcsjQsBUv0zWIOtxo8wN/rOE932uxv
VNRxUYncnabI06mecgLu5s3FKhvpgo4cFYP3r9Uitxs3SVtO/AIF8Upg0MZebCyD
R0HsxYS2/QFpa3kY1dPNHPn6DGGT4nhlFIjyAmVyq6NKSHRaWk8V/ToSGsQTTvnq
8h4+fgpad9BxP7QFnG7KxtrzC3/YKCrM5vSQZTxUoecgVjEgSW2h8iPd50FTWOKM
QISVo0ZUQWMOPEl4mWLmOGoe2GsyFRHV5mxnCe3ua+8t/Well/v2BZTybBXb3he6
jzcV1+vIUnFwj9geUl1jjgYd/4Our/4IVT3TyYAHLNXAuG6NHF6Dqrl7gP2tpSwO
BPNYZUkN8P3NC5EdkVlZvJ8BwdFmhqfigCowEJ05iyHpAgMBAAE=
-----END PUBLIC KEY-----
KEY
  if ! printf 'Macbuild %s\n%s\n' "$version" "$digest" | /usr/bin/openssl dgst -sha256 -verify "$temp/public" -signature "$temp/signature"; then
    echo 'Cannot verify the release signature. Installation stopped.' >&2
    exit 1
  fi
  fetch "$channel/download/v$version/Macbuild.zip" "$temp/Macbuild.zip"
  actual=$(/usr/bin/openssl dgst -sha256 "$temp/Macbuild.zip")
  if [[ "${actual##* }" != "$digest" ]]; then
    echo 'Download failed verification. Installation stopped.' >&2
    exit 1
  fi
  /usr/bin/ditto -x -k "$temp/Macbuild.zip" "$temp"
  if [[ -t 1 ]] && ( : </dev/tty ) 2>/dev/null; then
    /bin/bash "$temp/Macbuild/install.command" </dev/tty
  else
    /bin/bash "$temp/Macbuild/install.command" </dev/null
  fi
}

install_macbuild
