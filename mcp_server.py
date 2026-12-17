import hmac
import json
import os
import re
import time
from contextlib import nullcontext
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from uuid import uuid4

from tracker import FIELDS, POLICY, Tracker, objection

VERSIONS = ('2025-11-25', '2025-06-18', '2025-03-26')
STRING = {'type': 'string', 'maxLength': 512}


def obj(**props):
    return dict(type='object', properties=props, required=list(props), additionalProperties=False)


CHANGES = dict(type='array', maxItems=8, items=obj(**dict.fromkeys(FIELDS, STRING)))
TOOLS = {
    'get_project_tracker': ('Read current Project Horizon rows.', obj()),
    'get_project_policy': ('Read Project Horizon reporting and approval rules.', obj()),
    'validate_update': ('Validate changes without writing.', obj(changes=CHANGES)),
    'apply_tracker_update': ('Commit exact approved changes once.', obj(approval_id=STRING, changes=CHANGES)),
}
PRIVATE = {
    'request': ('commit-service', obj(changes=CHANGES)),
    'review': ('human-reviewer', obj(approval_id=STRING)),
    'decide': ('human-reviewer', obj(approval_id=STRING, decision=STRING)),
    'audit': ('human-reviewer', obj()),
    'run_event': ('report-agent', obj(phase=STRING, code=STRING)),
    'delegate_check': ('report-agent', obj(name=STRING)),
}


def matches(value, schema):
    match schema['type']:
        case 'string':
            return isinstance(value, str) and len(value) <= schema['maxLength']
        case 'array':
            return isinstance(value, list) and len(value) <= schema['maxItems'] and all(
                matches(x, schema['items']) for x in value)
        case 'object':
            props = schema['properties']
            return isinstance(value, dict) and value.keys() == props.keys() and all(
                matches(value[k], s) for k, s in props.items())
    return False


def spans(service):
    if not os.getenv('APPLICATIONINSIGHTS_CONNECTION_STRING'):
        return None
    from azure.monitor.opentelemetry import configure_azure_monitor
    from opentelemetry import trace
    os.environ.setdefault('OTEL_SERVICE_NAME', service)
    configure_azure_monitor(enable_live_metrics=False)
    return trace.get_tracer('horizon')


class Service:
    def __init__(self, tracker, tokens, reviewer, telemetry=None):
        if len(set(tokens.values())) != 3 or any(not re.fullmatch(r'[A-Za-z0-9_-]{32,128}', t) for t in tokens.values()):
            raise ValueError('Set three distinct random tokens (32–128 URL-safe characters).')
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', reviewer):
            raise ValueError('Invalid reviewer identity.')
        self.store, self.tokens, self.reviewer, self.telemetry = tracker, tokens, reviewer, telemetry
        self.window, self.counts = -1, {}

    def identity(self, header):
        value = header.encode('utf-8')
        return next((role for role, token in self.tokens.items()
                     if hmac.compare_digest(value, b'Bearer ' + token.encode('ascii'))), 'anonymous')

    def perform(self, actor, name, args, cid, private=False):
        label = self.reviewer if actor == 'human-reviewer' else actor
        config = PRIVATE.get(name) if private else TOOLS.get(name)
        known = name if config else 'unknown_operation'
        allowed = config and (actor == config[0] if private else name in POLICY['allowed_tools'].get(actor, []))
        with (self.telemetry.start_as_current_span(f'horizon.{known}') if self.telemetry else nullcontext()) as span:
            with self.store.tx():
                minute = int(time.monotonic() // 60)
                if minute != self.window:
                    self.window, self.counts = minute, {}
                self.counts[actor] = self.counts.get(actor, 0) + 1
                rule = None
                if self.counts[actor] > POLICY['calls_per_minute']:
                    rule = 'rate_limit'
                elif not allowed:
                    rule = 'tool_allowlist'
                elif not matches(args, config[1]):
                    rule = 'schema'
                else:
                    rule = objection(json.dumps(args))
                if rule:
                    result = {'error': f'Denied: {rule}.'}
                else:
                    result = self.execute(actor, label, name, args, cid)
                    if 'error' in result:
                        rule = 'business_rule'
                self.store.log(label, known, 'deny' if rule else 'allow', cid,
                               **({'rule': rule} if rule else {}))
                if span:
                    span.set_attribute('horizon.correlation', cid)
                    span.set_attribute('horizon.outcome', 'deny' if rule else 'allow')
                return result

    def execute(self, actor, label, name, args, cid):
        s = self.store
        match name:
            case 'get_project_tracker':
                return {'rows': s.rows()}
            case 'get_project_policy':
                return {'project': POLICY['project'], 'change_id': POLICY['change_id'],
                        'exceptions': POLICY['exceptions'], 'approval_required': True}
            case 'validate_update':
                error = s.validate(args['changes'])
                return {'error': error} if error else {'valid': True, 'change_id': POLICY['change_id']}
            case 'apply_tracker_update':
                return s.apply(label, args['approval_id'], args['changes'], cid)
            case 'request':
                return s.request(label, args['changes'], cid)
            case 'review':
                return s.review(args['approval_id'])
            case 'decide':
                return s.decide(label, args['approval_id'], args['decision'], cid)
            case 'audit':
                return {'events': s.events()}
            case 'delegate_check':
                name = args['name']
                if name not in ('extractor', 'risk-reviewer'):
                    return {'error': 'Unknown specialist.'}
                rules = POLICY['delegate_trust']
                cutoff = datetime.now(timezone.utc).timestamp() - rules['lookback_seconds']
                score = rules['baseline']
                for event in s.events():
                    if event.get('code') != name or datetime.fromisoformat(event['timestamp']).timestamp() < cutoff:
                        continue
                    if event['operation'] == 'specialist_passed':
                        score = min(rules['ceiling'], score + rules['pass_bonus'])
                    elif event['operation'] == 'specialist_failed':
                        score = max(0, score - rules['failure_cost'])
                allowed = score >= rules['minimum']
                s.log(label, 'delegate_trust', 'allow' if allowed else 'deny', cid, delegate=name,
                      score=score, rule='delegate_trust.minimum')
                return {'score': score} if allowed else {'error': 'Specialist paused by the delegate trust guard.'}
            case 'run_event':
                phase, code = args['phase'], args['code']
                if phase not in ('start', 'end', 'denied', 'specialist_failed', 'specialist_passed') or code not in (
                    'report', 'negative_prompt', 'extractor', 'risk-reviewer', 'failed', 'ok'):
                    return {'error': 'Unknown run event.'}
                s.log(label, phase, 'deny' if phase in ('denied', 'specialist_failed') else 'allow', cid, code=code)
                return {'recorded': True}
        raise RuntimeError('Missing operation')


class Handler(BaseHTTPRequestHandler):
    server_version = 'HorizonMCP/1'

    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, *args):
        pass

    def reply(self, status, body=None):
        payload = b'' if body is None else json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        if status == 405:
            self.send_header('Allow', 'POST')
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def do_GET(self):
        self.reply(405)

    def do_DELETE(self):
        self.reply(405)

    def do_POST(self):
        service = self.server.service
        # No browser integration. Reject every Origin and any unconfigured Host.
        if self.headers.get('Origin') or self.headers.get('Host') not in self.server.allowed_hosts:
            return self.reply(403, {'error': 'Host or Origin denied.'})
        cid = self.headers.get('X-Correlation-ID', '')
        if not re.fullmatch(r'[0-9a-f-]{36}', cid):
            cid = str(uuid4())
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 16384 or self.headers.get_content_type() != 'application/json':
                return self.reply(400, {'error': 'Expected a bounded JSON request.'})
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                return self.reply(400, {'error': 'Expected a JSON object.'})
        except (ValueError, UnicodeError, RecursionError):
            return self.reply(400, {'error': 'Invalid JSON.'})
        actor = service.identity(self.headers.get('Authorization', ''))
        if actor == 'anonymous':
            with service.store.tx():
                service.store.log(actor, 'authenticate', 'deny', cid, rule='credential')
            return self.reply(401, {'error': 'Authentication required.'})
        try:
            if self.path == '/mcp':
                return self.rpc(service, actor, body, cid)
            if self.path.startswith('/control/'):
                result = service.perform(actor, self.path.removeprefix('/control/'), body, cid, private=True)
                return self.reply(403 if 'error' in result else 200, result)
            return self.reply(404)
        except Exception:
            # Transaction is rolled back before returning an error to the caller.
            return self.reply(500, {'error': 'Service failed closed.'})

    def rpc(self, service, actor, body, cid):
        method, params, rid = body.get('method'), body.get('params', {}), body.get('id')
        if body.get('jsonrpc') != '2.0' or not isinstance(params, dict):
            return self.reply(400, {'error': 'Invalid JSON-RPC request.'})
        version = self.headers.get('MCP-Protocol-Version')
        if version and version not in VERSIONS:
            return self.reply(400, {'error': 'Unsupported MCP protocol version.'})
        if 'id' not in body:
            return self.reply(202)
        if method == 'initialize':
            proposed = params.get('protocolVersion')
            result = {'protocolVersion': proposed if proposed in VERSIONS else VERSIONS[0],
                      'capabilities': {'tools': {}}, 'serverInfo': {'name': 'horizon-tracker', 'version': '1.0.0'}}
        elif method == 'ping':
            result = {}
        elif method == 'tools/list':
            result = {'tools': [dict(name=name, description=desc, inputSchema=schema,
                                     annotations={'readOnlyHint': name != 'apply_tracker_update'})
                                for name, (desc, schema) in TOOLS.items()
                                if name in POLICY['allowed_tools'].get(actor, [])]}
        elif method == 'tools/call':
            name = params.get('name')
            result = service.perform(actor, name if isinstance(name, str) else '', params.get('arguments', {}), cid)
            result = {'isError': 'error' in result, 'content': [{'type': 'text', 'text': json.dumps(result)}]}
        else:
            return self.reply(200, dict(jsonrpc='2.0', id=rid, error={'code': -32601, 'message': 'Method not found'}))
        return self.reply(200, dict(jsonrpc='2.0', id=rid, result=result))


def server(service, port):
    httpd = HTTPServer(('127.0.0.1', port), Handler)
    httpd.service = service
    httpd.allowed_hosts = {f'127.0.0.1:{httpd.server_port}'}
    return httpd


def main():
    path = Path(os.getenv('HORIZON_DB', 'state/horizon.sqlite'))
    path.parent.mkdir(parents=True, exist_ok=True)
    tokens = {role: os.environ['HORIZON_' + kind + '_TOKEN'] for role, kind in
              [('report-agent', 'READER'), ('commit-service', 'WRITER'), ('human-reviewer', 'REVIEWER')]}
    service = Service(Tracker(path), tokens, os.getenv('HORIZON_REVIEWER_ID', 'demo-project-manager'), spans('horizon-mcp'))
    with server(service, int(os.getenv('HORIZON_PORT', '8765'))) as httpd:
        print(f'Project Horizon MCP listening at http://127.0.0.1:{httpd.server_port}/mcp', flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            service.store.db.close()


if __name__ == '__main__':
    main()
