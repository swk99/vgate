#!/usr/bin/env bash
# Download the public datasets into DIR (default: data/, ignored by git). About 14 GB unpacked.
# usage: public/fetch.sh [retailrocket|flaws|otto ...]   Read each licence in public/README.md first.
set -euo pipefail
dir=${DIR:-data}
kaggle=https://www.kaggle.com/api/v1/datasets/download
get(){ # url file sha256
  mkdir -p "$(dirname "$2")"
  [ -f "$2" ] || { curl -fL --retry 3 --retry-delay 170 -o "$2.part" "$1"; mv "$2.part" "$2"; }
  echo "$3  $2" | sha256sum -c -
}
[ $# -gt 0 ] || set -- retailrocket flaws otto
for name; do
  case $name in
    retailrocket) get $kaggle/retailrocket/ecommerce-dataset $dir/rocket/r.zip 5dc06173eaa4a4d3b0a5f6afc4daffb0218d95e409aaacba5fdaa0214eacf2a2
      unzip -oq $dir/rocket/r.zip events.csv -d $dir/rocket;;
    flaws) get https://summitroute.com/downloads/flaws_cloudtrail_logs.tar $dir/flaws/f.tar f26c2b8da56bb00d695a57f00f86208117582b9216bb52424d68e718ca2a96aa
      tar xf $dir/flaws/f.tar -C $dir/flaws;;
    otto) get $kaggle/otto/recsys-dataset $dir/otto/o.zip d2ff7ce4b709ab6bff96adda843e42c4d094ae17d510e84822e4a9d31bbca888
      unzip -oq $dir/otto/o.zip -d $dir/otto;;
    *) echo "unknown dataset $name" >&2; exit 2;;
  esac
done
