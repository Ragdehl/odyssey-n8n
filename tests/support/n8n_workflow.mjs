// Render workflows/odyssey-online.ts without n8n: a stand-in for @n8n/workflow-sdk records each
// node's parameters, so tests can execute the exact Code-node JavaScript that n8n would run.
import {readFile} from "node:fs/promises";

export async function renderOnlineWorkflow(environment) {
  const source = await readFile(new URL("../../workflows/odyssey-online.ts", import.meta.url), "utf8");
  const body = source
    .replace("import { expr, node, trigger, workflow } from '@n8n/workflow-sdk';", "")
    .replace("export default workflow(", "return workflow(");
  const nodes = new Map();
  const chain = () => new Proxy({}, {get: () => () => chain()});
  const record = ({config}) => { nodes.set(config.name, config.parameters ?? {}); return chain(); };
  new Function("expr", "node", "trigger", "workflow", "process", body)(
    (value) => value, record, record, () => chain(), {env: environment},
  );
  return {code: (name) => nodes.get(name)?.jsCode, parameters: (name) => nodes.get(name)};
}

export const DEV_ENV = {ODYSSEY_WORKFLOW_ENVIRONMENT: "DEV", ODYSSEY_WORKFLOW_RUNTIME_URL: "http://127.0.0.1:28766/execute", ODYSSEY_DEV_STABLE_USER_ID: "ed84d11f-7300-45bd-beb0-cda649981dd9"};
export const PROD_ENV = {ODYSSEY_WORKFLOW_ENVIRONMENT: "PROD", ODYSSEY_WORKFLOW_RUNTIME_URL: "http://127.0.0.1:28766/execute"};
