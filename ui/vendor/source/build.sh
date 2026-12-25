#!/usr/bin/env bash
# Bundle the console's outside parts, so that it needs no network and no build step to run.
set -euo pipefail
cd "$(dirname "$0")"
npm ci --ignore-scripts --no-audit --no-fund
node node_modules/esbuild/install.js
npx esbuild entry.js --bundle --minify --format=esm --target=es2022 --legal-comments=none --outfile=../vendor.js
cp node_modules/@xterm/xterm/css/xterm.css ../xterm.css
cp node_modules/@fontsource-variable/archivo/files/archivo-latin-standard-normal.woff2 ../archivo.woff2
{
  for name in @xterm/xterm @xterm/addon-fit codemirror @codemirror/{autocomplete,commands,language,legacy-modes,lint,search,state,view} \
    @lezer/{common,highlight,lr} @marijn/find-cluster-break crelt style-mod w3c-keyname @fontsource-variable/archivo; do
    echo "== $name $(node -p "require('./node_modules/$name/package.json').version")"
    cat "node_modules/$name/LICENSE" 2>/dev/null || cat "node_modules/$name/LICENSE.md"
    echo
  done
} | sed -e :a -e '/^\n*$/{$d;N;ba' -e '}' > ../LICENSES.txt
