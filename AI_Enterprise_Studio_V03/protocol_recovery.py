"""Protocol recovery without extra turns, extra authorization or invented evidence."""
import json
from departments import protocol_diagnostics

def invalid_events(c,mid,tid):
    return protocol_diagnostics.invalid_events(c,mid,tid,json=json)

def last_read(c,t):
    return protocol_diagnostics.last_read(c,t,json=json)

def corrective(c,t):
    return protocol_diagnostics.corrective(c,t,json=json)

def recovery_task(c,mid,cfg):
    return protocol_diagnostics.recovery_task(c,mid,cfg,last_read=last_read,corrective=corrective,json=json)
