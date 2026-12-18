# Communication Contract — ALWAYS ACTIVE

When code makes or answers a call between two J. Apps services (APIs, bridges,
webhooks, jobs, service tokens), resolve the Communication Contract:

```text
communication-contract detect .
communication-contract init .      # only when communication_contract.json is missing
communication-contract plan .
communication-contract gate .      # before saying done
```

- Every action is declared: the receiver lists it in `serves` (schema,
  `max_bytes`, callers, transport), the caller in `calls`.
- One key per calling service, from OpenBao; never shared. Requests are signed
  with jcomm (RFC 9421, HMAC-SHA256); the caller identity comes only from the
  verified signature, never from a header or body field.
- JSON Schema per action: closed objects, bounded strings and arrays.
- 60 s window plus nonce replay cache; TLS off-host; refusals without payload
  echo or stack traces.
- Listen only on ports declared in `listen` (scope, reason); call only the URL in
  the declared `endpoint_env`. Verdicts and latency go to the Analytics
  Contract sender when analytics is on.
- Vendored jcomm copies stay byte-identical to the runtime (only the header is
  your own); a Stop hook runs the gate on edited files, treat its block as mandatory.
- Which services talk to each other is the human's decision; ask, never invent.
