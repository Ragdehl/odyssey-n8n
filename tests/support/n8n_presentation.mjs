// Executable n8n product presentation nodes (DEV render), for parity tests against the Python edge.
import {DEV_ENV, renderOnlineWorkflow} from "./n8n_workflow.mjs";

export async function loadN8nPresentation() {
  const rendered = await renderOnlineWorkflow(DEV_ENV);
  const codes = {
    routeCode: rendered.code("Route bounded product result"),
    projectCode: rendered.code("Project saved conversation result"),
    directCode: rendered.code("Return product response"),
  };
  const route = new Function("$input", "$", codes.routeCode);
  const direct = new Function("$input", "$", codes.directCode);
  const project = new Function("$input", codes.projectCode);
  const json = (value) => JSON.parse(JSON.stringify(value));
  return {
    codes,
    /** Browser JSON for one /api/request delivery, as n8n answers it after persistence. */
    deliver(r, body) {
      const $ = () => ({item: {json: {body}}});
      const routed = route({first: () => ({json: r})}, $)[0].json;
      const routed$ = (name) => ({item: {json: name === "Route bounded product result" ? routed : {body}}});
      return json(direct({first: () => ({json: {}})}, routed$)[0].json);
    },
    /** Body of the /api/conversation answer for one runtime conversation response. */
    projectConversation(value) {
      const item = project({first: () => ({json: value})})[0].json;
      return json(item.body || item);
    },
  };
}
