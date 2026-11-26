# Historical n8n DNS incident record

**Inactive historical record. This is not an operational procedure or release gate.** The
preflight utility described here has been removed and must not be used as a prerequisite for
current Odyssey work.

During the Phase 23E incident, production n8n experienced intermittent `EAI_AGAIN` failures while
the host resolver remained healthy. Historical investigation attributed the difference to Docker
resolver forwarding retained by an older n8n container. At that time, the existing n8n service was
recreated and subsequent bounded DNS checks succeeded. Those observations document that incident
only; they do not authorize current production access, container changes, provider calls, or any
new DNS gate.
