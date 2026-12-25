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
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEApA2Difn4FhFyQSjG/0TE
yAJmH6xQFibQArYZEUaVSEPmit/R60NhZrTOmrfzKLyr/Sh0kb6tXeWKu2IkUxOA
CaqZqUaoQ8KsULED+YI0H/N+xFZFyBX18X3Du9f11e/EQikiNr4UVcvTX5xYclkP
3H1I/81h4jeRGovKGTD8gLntS+LRNS/oVHOPMVATjNYQdoesOXJZRnEnp3UxuFMK
vjqy07U/eHxR/b76Ay/gyZxjV7I6bFEsP656Y72WCcxzrxvMtXYxSmxKEURIjWJz
so7czwOqrbjMgRB21TjMkvwwPfdoApJx7oG6MwcTCYHDlCQ5B+15yRXA5gPFkOai
PdLbwpkIbQnDtEnG1DQv7y2GAkZnGH2wlbL5508a8rfqkKxvCwY2gJ7iExlQEDuQ
B0JA0pfWHvf2zxoJsiOx8AkQWBaYWwdcWROrOY1th6SmhSIc6SPu/h35s3um0yCe
30MEhXw4wcSfjdKantS+o3GO4nv5ilRUsElgxTMCDq2LAgMBAAE=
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
