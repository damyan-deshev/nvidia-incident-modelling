"""Canonical source-version receipt identity used by replay."""
import json
from data import sha
class ReceiptStore:
 def __init__(self):self.records={}
 def accept(self,receipt):
  kind=receipt['kind'];record=receipt['record']
  if kind not in ('change','telemetry'):raise ValueError('Unknown receipt kind')
  key=record['change_id' if kind=='change' else 'telemetry_id']
  digest=sha(json.dumps(record,sort_keys=True,default=str))
  if key in self.records:
   if self.records[key]['digest']!=digest:raise ValueError('Conflicting source version: '+key)
   return 'duplicate'
  self.records[key]={'digest':digest,'receipt':receipt}
  return 'accepted'
