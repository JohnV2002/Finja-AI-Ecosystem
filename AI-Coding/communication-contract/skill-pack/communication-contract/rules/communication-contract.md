# Communication Contract

For code that makes or answers calls between J. Apps services, follow the root
`communication_contract.json`. Sign requests with jcomm (RFC 9421, one key per
caller), declare every action with a schema and size limit, take the caller
only from the verified signature. Run `communication-contract gate .` before
saying done.
