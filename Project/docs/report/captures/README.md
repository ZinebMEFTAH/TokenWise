# Screenshots for the report

Put each screenshot here with the exact file name below (PNG). The report picks them up by name.

Before starting: `minikube start`, then in a terminal that stays open
`kubectl -n istio-system port-forward deployment/istio-ingressgateway 31380:8080`,
and `set -a; . Project/.env; set +a` to load the keys.

| File | What to capture | How |
|---|---|---|
| `01-ci.png` | GitHub Actions: the 5 workflows green | github.com/ZinebMEFTAH/TokenWise/actions |
| `02-dockerhub.png` | Docker Hub: the `zineb36/tokenwise-*` images | hub.docker.com/u/zineb36 |
| `03-pods.png` | All pods 2/2 (postgres 1/1), services, volumes | `kubectl -n tokenwise get pods,svc,pvc` |
| `04-kiali.png` | Mesh graph with mTLS padlocks | `kubectl -n istio-system port-forward svc/kiali 20001:20001`, open localhost:20001/kiali, Traffic Graph, namespace tokenwise, Display: Security + Response time (send a few questions first) |
| `05-console-team.png` | Team view: a question answered by the model, then the same question answered from the cache, with the usage panel | http://localhost:31380 with `$TOKENWISE_KEY` |
| `06-console-admin.png` | Admin view: teams table and answers to validate | http://localhost:31380 with `$TOKENWISE_ADMIN_KEY` |
| `07-multilingual.png` | A French question validated, then the English one served from the cache | same console: ask in French, approve it in the admin view, ask in English |
| `08-security-check.png` | 10/10 OK | `Project/k8s/security-check.sh` |
| `09-networkpolicy-check.png` | 4/4 OK | `Project/k8s/networkpolicy-check.sh` |
| `10-rbac-check.png` | 12/12 OK + Forbidden errors | `Project/k8s/rbac-check.sh` |
| `11-events-demo.png` | Events waiting in Redis while the consumer is stopped, then caught up | `Project/k8s/events-demo.sh` |
| `12-labs-therence.png` | Google Labs profile activity, Therence | |
| `google-labs-zineb.png` | Google Labs profile activity, Zineb | |
