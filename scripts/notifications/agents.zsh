_markveil_cli() {
  local tool=$1
  shift
  local binary=${commands[$tool]} arg
  if [[ -z $TMUX && -t 0 && -t 1 && -n $binary ]]; then
    for arg in "$@"; do
      case $tool:$arg in
        *:--help|*:-h|*:--version|*:-V|agy:-p*|agy:--print*|agy:--headless*|codex:exec|codex:e|codex:login|codex:logout|codex:mcp*|codex:app-server|codex:completion|codex:review|codex:features|codex:sandbox|codex:debug|codex:apply|codex:cloud)
          command "$tool" "$@"; return ;;
      esac
    done
    command tmux -L markveil new-session -s "mv-$tool-$(cat /proc/sys/kernel/random/uuid)" -c "$PWD" -- "$binary" "$@"
  else
    command "$tool" "$@"
  fi
}
agy() { _markveil_cli agy "$@"; }
codex() { _markveil_cli codex "$@"; }
