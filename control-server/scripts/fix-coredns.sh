#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
node=k3d-control-server-0
image=rancher/mirrored-coredns-coredns:1.14.3
k=(/usr/local/sbin/cicd-kubectl -n kube-system)
ctr=(docker exec -i "$node" ctr --address /run/k3s/containerd/containerd.sock -n k8s.io images)
actual=$("${k[@]}" get deploy coredns -o jsonpath='{.spec.template.spec.containers[?(@.name=="coredns")].image}')
echo "CoreDNS image: $actual"
[[ ${actual#docker.io/} == "$image" ]] || { echo '镜像与离线包不一致，未修改集群'; exit 1; }
sha256sum -c coredns-1.14.3.tar.sha256
"${ctr[@]}" import - < coredns-1.14.3.tar
"${ctr[@]}" ls -q | grep -Fx "docker.io/$image"
policy=$("${k[@]}" get deploy coredns -o jsonpath='{.spec.template.spec.containers[?(@.name=="coredns")].imagePullPolicy}')
if [[ $policy == Always ]]; then
  "${k[@]}" patch deploy coredns --type=strategic -p '{"spec":{"template":{"spec":{"containers":[{"name":"coredns","imagePullPolicy":"IfNotPresent"}]}}}}'
elif [[ $("${k[@]}" get deploy coredns -o jsonpath='{.status.readyReplicas}') == '' ]]; then
  "${k[@]}" rollout restart deployment/coredns
fi
if ! "${k[@]}" rollout status deployment/coredns --timeout=120s; then
  "${k[@]}" get pods -l k8s-app=kube-dns -o wide
  "${k[@]}" get events --sort-by=.lastTimestamp | tail -15
  exit 1
fi
"${k[@]}" get endpointslice -l kubernetes.io/service-name=kube-dns
/usr/local/sbin/cicd-kubectl -n argocd annotate application demo argocd.argoproj.io/refresh=hard --overwrite
/usr/local/sbin/cicd-kubectl -n argocd get application demo
