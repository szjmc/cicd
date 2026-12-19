#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID == 0 ]] || exit 1
read -rp 'Gitee GitOps HTTPS URL: ' REPO_URL
[[ $REPO_URL =~ ^https://gitee.com/[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+(\.git)?$ ]]
read -rp 'Gitee read-only account username: ' REPO_USER
read -rsp 'Gitee password/token accepted by Git HTTPS: ' REPO_PASSWORD
echo
export REPO_URL REPO_USER REPO_PASSWORD
python3 - <<'PY' | cicd-kubectl apply -f -
import json,os
print(json.dumps({'apiVersion':'v1','kind':'Secret','metadata':{'name':'gitee-gitops','namespace':'argocd','labels':{'argocd.argoproj.io/secret-type':'repository'}},'type':'Opaque','stringData':{'type':'git','url':os.environ['REPO_URL'],'username':os.environ['REPO_USER'],'password':os.environ['REPO_PASSWORD']}}))
PY
unset REPO_PASSWORD
