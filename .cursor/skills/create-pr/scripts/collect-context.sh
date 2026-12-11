#!/usr/bin/env bash
# Collect git context for create-pr. Prints structured sections.
# Never prints remote URLs or token file contents (both may contain credentials).
set -euo pipefail

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "error: not a git repository" >&2
  exit 1
fi

branch="$(git branch --show-current 2>/dev/null || true)"
if [[ -z "${branch}" ]]; then
  echo "error: detached HEAD; check out a branch first" >&2
  exit 1
fi

repo_root="$(git rev-parse --show-toplevel)"
parent_dir="$(dirname "${repo_root}")"

token_file=""
token_file_label="none"
for candidate in "${parent_dir}/token.txt" "${parent_dir}/token txt" "${repo_root}/token.txt"; do
  if [[ -f "${candidate}" ]]; then
    token_file="${candidate}"
    break
  fi
done
if [[ -n "${token_file}" ]]; then
  if [[ "${token_file}" == "${parent_dir}/"* ]]; then
    token_file_label="../$(basename "${token_file}")"
  else
    token_file_label="$(basename "${token_file}")"
  fi
  # Shell exports for later gh calls in this process only. Never echo this value.
  GH_TOKEN="$(tr -d '[:space:]' < "${token_file}")"
  export GH_TOKEN
fi

slug_from_remote() {
  local url="$1"
  url="${url%.git}"
  url="${url#*://}"
  if [[ "${url}" == *"@"* ]]; then
    url="${url#*@}"
  fi
  url="${url#github.com:}"
  url="${url#github.com/}"
  if [[ "${url}" =~ ^[^/]+/[^/]+$ ]]; then
    printf '%s\n' "${url}"
    return 0
  fi
  return 1
}

origin_slug=""
upstream_slug=""
if origin_url="$(git remote get-url origin 2>/dev/null)"; then
  origin_slug="$(slug_from_remote "${origin_url}" || true)"
fi
if upstream_url="$(git remote get-url upstream 2>/dev/null)"; then
  upstream_slug="$(slug_from_remote "${upstream_url}" || true)"
fi

token_login="none"
pr_repo=""
pr_base="main"
pr_head="${branch}"
pr_is_fork="false"
push_remote="origin"

if command -v gh >/dev/null 2>&1; then
  token_login="$(gh api user --jq .login 2>/dev/null || echo unauthorized)"
  if [[ -n "${origin_slug}" ]]; then
    meta="$(gh api "repos/${origin_slug}" --jq '{fork:.fork,parent:(.parent.full_name // ""),login:.owner.login,name:.name,default:.default_branch}' 2>/dev/null || true)"
    if [[ -n "${meta}" ]]; then
      pr_is_fork="$(printf '%s' "${meta}" | jq -r .fork)"
      origin_login="$(printf '%s' "${meta}" | jq -r .login)"
      origin_name="$(printf '%s' "${meta}" | jq -r .name)"
      origin_default="$(printf '%s' "${meta}" | jq -r .default)"
      parent="$(printf '%s' "${meta}" | jq -r .parent)"
      if [[ "${pr_is_fork}" == "true" && -n "${parent}" && "${parent}" != "null" ]]; then
        pr_repo="${parent}"
        pr_head="${origin_login}:${branch}"
        parent_default="$(gh api "repos/${parent}" --jq .default_branch 2>/dev/null || true)"
        if [[ -n "${parent_default}" ]]; then
          pr_base="${parent_default}"
        fi
      else
        pr_repo="${origin_login}/${origin_name}"
        pr_head="${origin_login}:${branch}"
        if [[ -n "${origin_default}" && "${origin_default}" != "null" ]]; then
          pr_base="${origin_default}"
        fi
      fi
    fi
  fi
fi

base_ref=""
if [[ "${pr_is_fork}" == "true" ]] && git show-ref --verify --quiet "refs/remotes/upstream/${pr_base}"; then
  base_ref="upstream/${pr_base}"
elif git show-ref --verify --quiet "refs/remotes/origin/${pr_base}"; then
  base_ref="origin/${pr_base}"
elif git show-ref --verify --quiet "refs/heads/${pr_base}"; then
  base_ref="${pr_base}"
else
  echo "error: cannot find base branch ${pr_base}" >&2
  exit 1
fi

existing_pr=""
if command -v gh >/dev/null 2>&1 && [[ -n "${pr_repo}" ]]; then
  # REST head=owner:branch. `gh pr list --head owner:branch` drops cross-fork PRs.
  existing_pr="$(gh api "repos/${pr_repo}/pulls?head=${pr_head}&state=open" --jq 'if length == 0 then "" else "OPEN \(.[0].html_url)" end' 2>/dev/null || true)"
fi

range_has_cursor="false"
if git merge-base --is-ancestor "${base_ref}" HEAD 2>/dev/null; then
  if git log "${base_ref}..HEAD" --format=%B | awk 'tolower($0) ~ /cursor/ { found=1 } END { exit found ? 0 : 1 }'; then
    range_has_cursor="true"
  fi
fi

tracking="$(git rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' 2>/dev/null || true)"
ahead_behind=""
if [[ -n "${tracking}" ]]; then
  ahead_behind="$(git rev-list --left-right --count "${tracking}...HEAD" 2>/dev/null || true)"
fi

echo "=== meta ==="
echo "branch: ${branch}"
echo "token_file: ${token_file_label}"
echo "token_login: ${token_login}"
echo "pr_repo: ${pr_repo:-unknown}"
echo "pr_base: ${pr_base}"
echo "pr_head: ${pr_head}"
echo "pr_is_fork: ${pr_is_fork}"
echo "push_remote: ${push_remote}"
echo "default_base: ${pr_base}"
echo "base_ref: ${base_ref}"
echo "upstream: ${tracking:-none}"
if [[ -n "${upstream_slug}" ]]; then
  echo "upstream_repo: ${upstream_slug}"
fi
if [[ -n "${ahead_behind}" ]]; then
  behind="${ahead_behind%%$'\t'*}"
  ahead="${ahead_behind##*$'\t'}"
  echo "ahead: ${ahead}"
  echo "behind: ${behind}"
fi
echo "existing_pr: ${existing_pr:-none}"
echo "range_has_cursor: ${range_has_cursor}"
echo

echo "=== status ==="
git status --short --branch
echo

echo "=== HEAD (latest git record) ==="
git log -1 --format=fuller
echo
echo "=== HEAD message (%B, includes trailers) ==="
git log -1 --format=%B
echo
git show --stat --format= HEAD
echo

echo "=== commits ${base_ref}..HEAD ==="
if git merge-base "${base_ref}" HEAD >/dev/null 2>&1; then
  git log --oneline "${base_ref}..HEAD"
  echo
  echo "=== diffstat ${base_ref}...HEAD ==="
  git diff --stat "${base_ref}...HEAD"
else
  echo "(no merge-base; using HEAD only)"
fi
