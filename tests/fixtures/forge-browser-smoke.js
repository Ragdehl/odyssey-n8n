import {mountNotes} from "../../odyssey_web/notes.js";

const baseSchema = {
  metadata_fields: [],
  types: [
    {id:"person",name:"Person",description:"A person referred to in notes.",presentation:{names:{es:"Persona",ca:"Persona",fr:"Personne",en:"Person"},short_description:"Personne mentionnée dans les notes."},examples:[],properties:[
      {id:"description",name:"Description",value_type:"string",required:false,filterable:true,description:"Physical appearance only.",presentation:{names:{es:"Descripción",ca:"Descripció",fr:"Description",en:"Description"},short_description:"Apparence physique."}},
      {id:"birth_date",name:"Birth date",value_type:"date",required:false,filterable:true,description:"Date of birth.",presentation:{names:{es:"Fecha de nacimiento",ca:"Data de naixement",fr:"Date de naissance",en:"Birth date"},short_description:"Date de naissance."}},
    ]},
    {id:"document",name:"Document",description:"A document note.",presentation:{names:{es:"Documento",ca:"Document",fr:"Document",en:"Document"},short_description:"Document de référence."},examples:[],properties:[]},
  ],
};
const state = {draft:null, published:null};
const clone = value => JSON.parse(JSON.stringify(value));
const page = {kind:"page",mode:"feed",sort:"relevance",ranking_version:"fixture",as_of:"2026-12-12T00:00:00Z",applied_filters:[],items:[],total:0,next_cursor:null};
const backendMode = new URLSearchParams(location.search).get("backend")==="runtime";
const backendEvidence = [];
window.confirm = message => { window.__forgeConfirmation = message; return true; };

const syntheticFetch = async (_url, options) => {
  const request = JSON.parse(options.body);
  const response = (value, ok=true) => ({ok,status:ok?200:409,json:async()=>value});
  switch (request.operation) {
    case "capabilities": return response({kind:"capabilities",types:clone(baseSchema.types),fields:[]});
    case "query": return response(clone(page));
    case "forge_begin":
      state.draft={kind:"forge_begin",draft_id:request.draft_id,workspace:"synthetic-workspace",actor:"synthetic-reviewer",base_revision:"fixture-r1",scope:request.scope,document:clone(baseSchema),revision:1,approved_revision:null,approved_by:null,history:[]};
      return response(clone(state.draft));
    case "forge_load": return state.draft ? response({...clone(state.draft),kind:"forge_load"}) : response({error:"draft unavailable"},false);
    case "forge_update":
      if (request.expected_revision!==state.draft.revision) return response({error:"stale draft revision"},false);
      state.draft.document=clone(request.document); state.draft.revision++;
      if (request.entry) state.draft.history.push(request.entry);
      state.draft.approved_revision=null; return response({...clone(state.draft),kind:"forge_update"});
    case "forge_translate":
      if (request.expected_revision!==state.draft.revision) return response({error:"stale draft revision"},false);
      state.draft.revision++;
      state.draft.history.push({role:"user",text:"Synthetic grouped localization save."});
      return response({kind:"forge_translate",draft:clone(state.draft)});
    case "forge_turn": {
      if (request.expected_revision!==state.draft.revision) return response({error:"stale draft revision"},false);
      const {scope}=state.draft;
      let assistant_text, explanation, property_suggestions=[];
      if (scope.kind==="create_property") {
        const person=state.draft.document.types.find(item=>item.id==="person");
        if (!person.properties.some(item=>item.id==="profession")) person.properties.push({id:"profession",name:"Profession",value_type:"string",required:false,filterable:true,description:"Métier exercé par la personne, uniquement lorsqu’il est connu.",presentation:{names:{fr:"Profession"},short_description:"Métier exercé, uniquement lorsqu’il est connu."}});
        assistant_text="Je propose Profession : une description brève et une définition qui précise ce qui compte comme métier et quand laisser la valeur vide.";
        explanation="Le catalogue de Personne ne contient pas de propriété équivalente. La proposition reste facultative et conserve le format texte filtrable déjà pris en charge.";
      } else {
        if (!state.draft.document.types.some(item=>item.id==="personnage")) state.draft.document.types.push({id:"personnage",name:"Personnage",description:"Rôle d’un personnage représenté dans une œuvre ou un récit. Une personne historique reste une Persona dans les faits biographiques; utiliser Personnage uniquement lorsque sa représentation narrative est l’objet des notes.",presentation:{names:{fr:"Personnage"},short_description:"Rôle représenté dans une œuvre ou un récit."},examples:[],properties:[]});
        assistant_text="Personnage peut convenir si vous suivez un rôle représenté dans une œuvre ou un récit. Le chevauchement avec Persona porte sur les cas où une personne réelle est représentée comme personnage; ses faits biographiques restent des facts de Persona. Le seul fait qu’une personne soit historique ne justifie pas Personnage.";
        explanation="La distinction dépend de ce qui est représenté: une personne réelle ou son rôle narratif. Le type et ses propriétés restent des propositions jusqu’à votre choix.";
        property_suggestions=[
          {name:"Œuvre d’origine",meaning:"Œuvre dont provient le personnage, lorsqu’elle est connue.",definition:"Œuvre narrative dans laquelle ce personnage est représenté.",value_type:"string",format_label:"Texte"},
          {name:"Auteur ou créateur",meaning:"Créateur attribué à l’œuvre ou au personnage.",definition:"Auteur ou créateur explicitement associé au personnage.",value_type:"string",format_label:"Texte"},
          {name:"Espèce",meaning:"Espèce du personnage, si cette distinction est pertinente.",definition:"Espèce explicitement attribuée au personnage.",value_type:"string",format_label:"Texte"},
        ];
      }
      state.draft.revision++;
      state.draft.history.push({role:"user",text:request.message},{role:"assistant",text:assistant_text,explanation,property_suggestions:property_suggestions.map((item,index)=>({...item,proposal_id:`fixture:${index}`}))});
      return response({kind:"forge_turn",assistant_text,explanation,property_suggestions,draft:clone(state.draft)});
    }
    case "forge_approve":
      state.draft.approved_revision=state.draft.revision; state.draft.approved_by=state.draft.actor;
      return response({...clone(state.draft),kind:"forge_approve"});
    case "forge_publish":
      if (state.draft.approved_revision!==request.expected_revision) return response({error:"exact revision approval required"},false);
      state.published=clone(state.draft.document); return response({...clone(state.draft),kind:"forge_publish"});
    default: return response({error:`unexpected ${request.operation}`},false);
  }
};

if(backendMode) {
  const nativeFetch=globalThis.fetch.bind(globalThis);
  globalThis.fetch=async (url,options) => {
    const request=JSON.parse(options.body);
    const response=await nativeFetch(url,options);
    const result=await response.clone().json();
    backendEvidence.push({operation:request.operation,request,status:response.status,result});
    if(request.operation==="forge_publish"&&response.ok) state.published=result;
    return response;
  };
} else globalThis.fetch=syntheticFetch;

mountNotes(document.querySelector("#root"),{endpoint:backendMode?"/notes":"/api/notes"});
const delay = ms => new Promise(resolve=>setTimeout(resolve,ms));
const byText = (root, selector, text) => [...root.querySelectorAll(selector)].find(element=>element.textContent.trim()===text);
const setField = (labelText, value) => {
  const label=[...document.querySelectorAll(".forge-field")].find(node=>node.querySelector("span")?.textContent.startsWith(labelText));
  if (!label) throw new Error(`Missing field: ${labelText}`);
  const input=label.querySelector("input,textarea,select"); input.value=value; input.dispatchEvent(new Event("input",{bubbles:true}));
};
const clickText = (root, selector, text) => {
  const element=byText(root,selector,text); if(!element) throw new Error(`Missing button: ${text}`); element.click(); return element;
};

async function run() {
  for(let i=0;i<60&&document.querySelector("#notes-schema-info")?.disabled;i++) await delay(50);
  await delay(150);
  const scenario=new URLSearchParams(location.search).get("scenario")||"profession-desktop";
  if(scenario==="suggestion-edit"&&sessionStorage.getItem("forge-suggestion-stage")==="resume") {
    const savedProof=JSON.parse(sessionStorage.getItem("forge-suggestion-proof")||"{}");
    sessionStorage.removeItem("forge-suggestion-stage");
    document.querySelector("#notes-create-type").click();
    for(let i=0;i<80&&!document.querySelector(".forge-page");i++) await delay(50);
    await delay(300);
    const page=document.querySelector(".forge-page");
    if(page?.dataset.forgeScope!=="create_type") throw new Error("Reloaded edit target replaced the persisted create_type scope");
    const card=[...document.querySelectorAll(".forge-suggestion")].find(item=>item.textContent.includes("Univers narratif"));
    if(!card?.querySelector("input[type=checkbox]")?.checked) throw new Error("Reload did not preserve the selected edited property");
    const translated=savedProof.result?.draft;
    const translationTarget=savedProof.request?.target;
    if(translationTarget?.kind!=="property"||translationTarget?.property_id!=="univers") throw new Error("Grouped translation did not target only the edited suggestion");
    if(translated?.scope?.kind!=="create_type") throw new Error("Property editing changed the persisted conversation scope");
    const property=translated.document.types.find(item=>item.id==="personnage")?.properties.find(item=>item.id==="univers");
    if(property?.presentation?.names?.fr!=="Univers narratif"||property?.presentation?.names?.en!=="Univers narratif") throw new Error("Active language or grouped translations were not preserved");
    if(property?.presentation?.short_descriptions?.en!=="Cadre fictif établi.") throw new Error("Translated brief meaning was not preserved");
    const beforeHistory=history.length;
    card.querySelector("input[type=checkbox]").click(); await delay(100);
    [...document.querySelectorAll(".forge-suggestion")].find(item=>item.textContent.includes("Univers narratif"))?.querySelector("input[type=checkbox]")?.click(); await delay(150);
    const restored=[...document.querySelectorAll(".forge-suggestion")].find(item=>item.textContent.includes("Univers narratif"));
    if(!restored?.querySelector("input[type=checkbox]")?.checked) throw new Error("Deselection/reselection lost the edited suggestion");
    if(history.length!==beforeHistory) throw new Error("Redrawing Forge pushed a duplicate browser history entry");
    const chat=document.querySelector(".forge-chat-form textarea"); chat.value="Conserva la propiedad editada en este tipo."; chat.dispatchEvent(new Event("input",{bubbles:true}));
    document.querySelector(".forge-chat-form button[type=submit]").click();
    for(let i=0;i<80&&backendEvidence.filter(item=>item.operation==="forge_turn").length<2;i++) await delay(50);
    const updatedDraft=backendEvidence.filter(item=>item.operation==="forge_turn").at(-1)?.result?.draft;
    if(updatedDraft?.scope?.kind!=="create_type") throw new Error("Next chat turn did not retain create_type scope");
    if(document.querySelectorAll(".forge-suggestions").length!==1||document.querySelectorAll(".forge-suggestion").length!==4) throw new Error("Current draft properties disappeared or duplicated after a turn without suggestions");
    const propertyIds=updatedDraft.document.types.find(item=>item.id==="personnage")?.properties.map(item=>item.id).sort();
    if(JSON.stringify(propertyIds)!==JSON.stringify(["auteur_createur","espece","oeuvre_origine","univers"].sort())) throw new Error("Next turn did not preserve the exact selected property set");
    document.querySelector(".forge-publication-actions button").click();
    for(let i=0;i<80&&!backendEvidence.some(item=>item.operation==="forge_publish");i++) await delay(50);
    const published=backendEvidence.find(item=>item.operation==="forge_publish")?.result;
    const publishedIds=published?.document?.types.find(item=>item.id==="personnage")?.properties.map(item=>item.id).sort();
    if(JSON.stringify(publishedIds)!==JSON.stringify(["auteur_createur","espece","oeuvre_origine","univers"].sort())) throw new Error("Explicit confirmation did not publish exactly the selected properties");
    if(!published?.published_revision||published.approved_revision!==published.published_revision) throw new Error("Publication was not tied to the explicitly approved revision");
    sessionStorage.removeItem("forge-suggestion-proof");
    const result={scenario,synthetic:true,backend:"RuntimeComposition HTTP",operations:backendEvidence.map(item=>({operation:item.operation,status:item.status})),scope:translated.scope,propertyIds:publishedIds,noLiveProvider:true};
    document.querySelector("#smoke-result").textContent=JSON.stringify(result);
    document.documentElement.dataset.smokeResult="PASS";
    window.__forgeSmokeResult=result;
    return;
  }
  if(["personnage","piso","dependency","dependency-removed","suggestion-edit","suggestion-edit-manual"].includes(scenario)) {
    document.querySelector("#notes-create-type").click();
    await delay(100);
    const chat=document.querySelector(".forge-chat-form textarea"); chat.value=scenario==="piso"?"Je veux créer un type pour comparer des logements et leurs visites : Piso.":"Crée Personnage et compare-le à Persona."; chat.dispatchEvent(new Event("input",{bubbles:true}));
    document.querySelector(".forge-chat-form button[type=submit]").click();
  } else {
    document.querySelector("#notes-schema-info").click(); await delay(80);
    clickText(document,".notes-definition-catalog-entry","Personne"); await delay(80);
    clickText(document,".forge-catalog-actions button","Nouvelle propriété"); await delay(100);
    if(scenario==="profession-manual") {
      const formats=[...document.querySelectorAll(".forge-field select option")].map(option=>option.textContent);
      if(!formats.some(value=>value.includes("Lien vers une note"))||!formats.some(value=>value.includes("Liste de liens vers des notes"))||!formats.some(value=>value.includes("planned"))) throw new Error(`Human format catalog omitted note, array[note], or enum constraints: ${JSON.stringify(formats)}`);
    }
    const chat=document.querySelector(".forge-chat-form textarea"); chat.value="Ajoute Profession à Personne avec une définition complète."; chat.dispatchEvent(new Event("input",{bubbles:true}));
    document.querySelector(".forge-chat-form button[type=submit]").click();
  }
  for(let i=0;i<80&&document.querySelectorAll(".forge-message").length<2;i++) await delay(50);
  await delay(500);
  if(!document.querySelector(".forge-type-card-message")?.textContent.includes(["personnage","dependency","dependency-removed","suggestion-edit","suggestion-edit-manual"].includes(scenario)?"Personnage":scenario==="piso"?"Piso":"Profession")) throw new Error("Proposal missing from the conversation card");
  const conversation=document.querySelector(".forge-conversation");
  if(getComputedStyle(conversation).display!=="flex"||conversation.getBoundingClientRect().width>900) throw new Error("Forge is not a centered single-column conversation");
  const composer=document.querySelector(".forge-chat-form");
  if(getComputedStyle(composer).position!=="sticky"||!composer.querySelector("textarea[aria-label]")) throw new Error("Chat composer is not accessible and sticky");
  const composerRect=composer.getBoundingClientRect();
  const messagesRect=document.querySelector(".forge-messages").getBoundingClientRect();
  if(composerRect.top<0||composerRect.bottom>innerHeight||messagesRect.bottom>composerRect.top) throw new Error("Sticky chat composer is hidden or overlaps the message scroller");
  if(document.querySelector(".forge-preview:not([hidden])")) throw new Error("A separate preview panel is visible");
  if(["personnage","piso","dependency","dependency-removed","suggestion-edit","suggestion-edit-manual"].includes(scenario)) {
    if(!document.querySelector(".forge-chart-preview figure.insight-chart-bar svg")) throw new Error("Automatic synthetic Iris preview did not render on the first turn");
    if(!document.querySelector(".forge-chart-preview").textContent.includes("fictif")) throw new Error("Chart is not labeled as fictional synthetic data");
  }
  if(scenario==="personnage"&&document.querySelectorAll(".forge-suggestion").length!==4) throw new Error("Expected four optional property suggestions");
  if(["personnage","piso"].includes(scenario)&&[...document.querySelectorAll(".forge-suggestion input[type=checkbox]")].some(input=>!input.checked)) throw new Error("Initial Hefesto suggestions should be selected in the draft");
  if(scenario==="piso"&&document.querySelectorAll(".forge-suggestion").length!==4) throw new Error("Expected four apartment properties");
  if(["dependency","dependency-removed"].includes(scenario)) {
    const card=[...document.querySelectorAll(".forge-suggestion")].find(item=>item.textContent.includes("Univers"));
    if(!card) throw new Error("Missing chart dependency suggestion Univers");
    const beforeTurns=backendEvidence.filter(item=>item.operation==="forge_turn").length;
    const choice=card.querySelector("input[type=checkbox]"); if(!choice?.checked) throw new Error("Suggested property should start selected");
    choice.click(); await delay(150);
    if(document.querySelector(".forge-chart-preview svg")) throw new Error("Removed chart dependency remained plotted");
    if(!document.querySelector(".forge-chart-preview")?.textContent.includes("Univers")) throw new Error("Removed chart dependency is not explained");
    if(scenario==="dependency") {
      [...document.querySelectorAll(".forge-suggestion")].find(item=>item.textContent.includes("Univers"))?.querySelector("input[type=checkbox]")?.click(); await delay(150);
      if(!document.querySelector(".forge-chart-preview svg")) throw new Error("Reselecting dependency did not restore the chart");
    }
    if(backendEvidence.filter(item=>item.operation==="forge_turn").length!==beforeTurns) throw new Error("Toggling selection called Hefesto or Iris again");
  }
  if(scenario==="profession-manual") {
    [...document.querySelectorAll(".forge-preview-property")].find(card=>card.textContent.includes("Profession"))?.querySelector(".forge-pencil")?.click();
    setField("Sens en bref","Métier exercé, uniquement lorsqu’il est connu.");
    setField("Définition complète","Profession désigne une activité professionnelle établie par les informations disponibles. Ne pas déduire ce métier d’un rôle ponctuel.");
  }
  if(scenario==="roundtrip") {
    [...document.querySelectorAll(".forge-preview-property")].find(card=>card.textContent.includes("Profession"))?.querySelector(".forge-pencil")?.click();
    setField("Sens en bref","Métier documenté dans les sources, modifiable manuellement.");
    document.querySelector(".forge-back").click();
    for(let i=0;i<60&&!document.querySelector(".notes-definition-sheet")?.open;i++) await delay(50);
    await delay(100);
    clickText(document,".forge-catalog-actions button","Reprendre le brouillon");
    await delay(200);
    if(![...document.querySelectorAll(".forge-field input")].some(input=>input.value==="Métier documenté dans les sources, modifiable manuellement.")) throw new Error("Manual edit was not preserved after returning to Hades");
    const approvalButton=document.querySelector(".forge-publication-actions button");
    if(!approvalButton) throw new Error("Explicit publication action is missing");
    approvalButton.click();
    if(!/Personne|Profession|Create|Créer/i.test(window.__forgeConfirmation||"")||/r[eé]vision\s+\d/i.test(window.__forgeConfirmation||"")) throw new Error("A human-readable confirmation was not presented");
    for(let i=0;i<80&&!state.published;i++) await delay(50);
    if(backendMode) {
      const publish=backendEvidence.find(item=>item.operation==="forge_publish"&&item.status===200)?.result;
      const capabilities=backendEvidence.filter(item=>item.operation==="capabilities").at(-1)?.result;
      if(!publish?.published_revision||!publish.document.types.find(type=>type.id==="person")?.properties.some(field=>field.id==="profession")) throw new Error("Runtime did not publish the explicitly approved revision");
      if(!capabilities?.fields.find(field=>field.id==="profession")?.operators.includes("eq")) throw new Error("Published property was not exposed to the real Notes filters");
    } else if(!state.published?.types.find(type=>type.id==="person")?.properties.some(field=>field.id==="profession")) throw new Error("Explicit synthetic confirmation did not publish Profession");
  }
  if(scenario==="suggestion-edit") {
    if(!backendMode) throw new Error("Suggestion edit reload evidence requires the isolated runtime fixture");
    let suggestion=[...document.querySelectorAll(".forge-suggestion")].find(item=>item.textContent.includes("Univers"));
    let choice=suggestion?.querySelector("input[type=checkbox]");
    if(!suggestion||!choice) throw new Error("Missing optional Univers suggestion");
    if(!choice.checked) { choice.click(); await delay(120); }
    suggestion=[...document.querySelectorAll(".forge-suggestion")].find(item=>item.textContent.includes("Univers"));
    choice=suggestion?.querySelector("input[type=checkbox]");
    const neighborIds=backendEvidence.filter(item=>item.operation==="forge_turn").at(-1)?.result?.draft?.document?.types.find(item=>item.id==="personnage")?.properties.map(item=>item.id).filter(id=>id!=="univers").sort()||[];
    choice.click(); await delay(120);
    suggestion=[...document.querySelectorAll(".forge-suggestion")].find(item=>item.textContent.includes("Univers"));
    if(!suggestion?.querySelector(".forge-pencil")?.disabled||suggestion.querySelector(".forge-pencil")?.getAttribute("aria-description")!="Sélectionnez la propriété avant de la modifier.") throw new Error("Deselected suggestion remains editable or has no localized explanation");
    const deselectedDoc=backendEvidence.filter(item=>item.operation==="forge_update").at(-1)?.result?.document;
    const deselectedProperties=deselectedDoc?.types.find(item=>item.id==="personnage")?.properties.map(item=>item.id).sort()||[];
    if(deselectedProperties.includes("univers")||JSON.stringify(deselectedProperties)!==JSON.stringify(neighborIds)) throw new Error("Editing a deselected suggestion changed the selection or a neighboring property");
    suggestion.querySelector("input[type=checkbox]").click(); await delay(120);
    suggestion=[...document.querySelectorAll(".forge-suggestion")].find(item=>item.textContent.includes("Univers"));
    const beforeHistory=history.length;
    suggestion?.querySelector(".forge-suggestion-heading .forge-pencil")?.click();
    if(!document.querySelector(".forge-page.forge-manual-open")) throw new Error("Suggestion pencil did not open the manual editor");
    setField("Nom","Univers narratif");
    setField("Sens en bref","Cadre fictif établi.");
    setField("Définition complète","Univers narratif explicitement associé au personnage représenté.");
    document.querySelector(".forge-editor button[type=submit]").click();
    for(let i=0;i<80&&!backendEvidence.some(item=>item.operation==="forge_translate");i++) await delay(50);
    if(document.querySelector(".forge-page").dataset.forgeScope!=="create_type") throw new Error("Manual property edit changed create_type scope");
    const translation=backendEvidence.find(item=>item.operation==="forge_translate");
    if(backendEvidence.filter(item=>item.operation==="forge_translate").length!==1) throw new Error("Manual save made more than one grouped translation request");
    if(translation?.request?.target?.kind!=="property"||translation.request.target.property_id!=="univers") throw new Error("Translation request did not identify only the edited suggestion");
    if(translation.result.draft.scope.kind!=="create_type") throw new Error("Runtime persisted a different scope during property translation");
    const edited=translation.result.draft.document.types.find(item=>item.id==="personnage")?.properties.find(item=>item.id==="univers");
    if(edited?.presentation?.names?.fr!=="Univers narratif"||edited?.presentation?.names?.en!=="Univers narratif") throw new Error("Grouped translation did not preserve the active name and fill another locale");
    if(edited?.presentation?.short_descriptions?.fr!=="Cadre fictif établi."||edited?.presentation?.short_descriptions?.en!=="Cadre fictif établi.") throw new Error("Grouped translation did not preserve the active brief and fill another locale");
    const untouched=translation.result.draft.document.types.find(item=>item.id==="personnage")?.properties.find(item=>item.id==="oeuvre_origine");
    if(untouched?.presentation?.names?.en!=="Source work"||untouched?.description!=="Œuvre narrative dans laquelle ce personnage est représenté.") throw new Error("Property translation changed a different proposal");
    if(history.length!==beforeHistory) throw new Error("Pencil redraw pushed a duplicate browser history entry");
    [...document.querySelectorAll(".forge-message .forge-type-card-message .forge-pencil, .forge-type-card-message .forge-pencil")][0]?.click();
    if(!document.querySelector(".forge-page.forge-manual-open")) throw new Error("Type pencil did not reopen the full-page editor");
    const typeName=[...document.querySelectorAll(".forge-field")].find(node=>node.querySelector("span")?.textContent.startsWith("Nom"))?.querySelector("input")?.value;
    const typeDefinition=[...document.querySelectorAll(".forge-field")].find(node=>node.querySelector("span")?.textContent.startsWith("Définition complète"))?.querySelector("textarea")?.value;
    if(typeName!=="Personnage"||!typeDefinition?.toLocaleLowerCase().includes("rôle d’un personnage")) throw new Error(`Type editor reused the previous property fields: ${typeName} / ${typeDefinition}`);
    setField("Sens en bref","Rôle narratif dans une œuvre.");
    document.querySelector(".forge-editor button[type=submit]").click();
    let savedType=null;
    for(let i=0;i<80;i++) { savedType=backendEvidence.filter(item=>item.operation==="forge_update").at(-1)?.result?.document?.types.find(item=>item.id==="personnage"); if(savedType?.presentation?.short_descriptions?.fr==="Rôle narratif dans une œuvre.") break; await delay(50); }
    if(savedType?.presentation?.short_descriptions?.fr!=="Rôle narratif dans une œuvre.") throw new Error("Type editor did not save its own brief description");
    if(!document.querySelector(".forge-type-card-message")?.textContent.includes("Rôle narratif dans une œuvre.")) throw new Error("Saved type edit did not return to the conversation preview");
    let checkbox=[...document.querySelectorAll(".forge-suggestion")].find(item=>item.textContent.includes("Univers narratif"))?.querySelector("input[type=checkbox]");
    checkbox?.click(); await delay(120);
    checkbox=[...document.querySelectorAll(".forge-suggestion")].find(item=>item.textContent.includes("Univers narratif"))?.querySelector("input[type=checkbox]");
    checkbox?.click(); await delay(160);
    if(![...document.querySelectorAll(".forge-suggestion")].find(item=>item.textContent.includes("Univers narratif"))?.querySelector("input[type=checkbox]")?.checked) throw new Error("Selection reversal lost the property edit");
    const restoredDraft=backendEvidence.filter(item=>item.operation==="forge_update").at(-1)?.result;
    const restoredProperty=restoredDraft?.document?.types.find(item=>item.id==="personnage")?.properties.find(item=>item.id==="univers");
    if(JSON.stringify(restoredProperty)!==JSON.stringify(edited)) throw new Error("Selection reversal did not restore the complete property snapshot");
    const restoredNeighbor=restoredDraft?.document?.types.find(item=>item.id==="personnage")?.properties.find(item=>item.id==="oeuvre_origine");
    if(JSON.stringify(restoredNeighbor)!==JSON.stringify(untouched)) throw new Error("Selection reversal changed a neighboring property");
    const chat=document.querySelector(".forge-chat-form textarea"); chat.value="Conserva la propiedad editada en este tipo."; chat.dispatchEvent(new Event("input",{bubbles:true}));
    document.querySelector(".forge-chat-form button[type=submit]").click();
    for(let i=0;i<80&&backendEvidence.filter(item=>item.operation==="forge_turn").length<2;i++) await delay(50);
    const updatedDraft=backendEvidence.filter(item=>item.operation==="forge_turn").at(-1)?.result?.draft;
    if(updatedDraft?.scope?.kind!=="create_type") throw new Error("Next chat turn did not retain create_type scope");
    const expectedIds=["auteur_createur","espece","oeuvre_origine","univers"].sort();
    const propertyIds=updatedDraft.document.types.find(item=>item.id==="personnage")?.properties.map(item=>item.id).sort();
    if(JSON.stringify(propertyIds)!==JSON.stringify(expectedIds)) throw new Error("Next turn did not preserve the selected property set");
    sessionStorage.setItem("forge-suggestion-proof",JSON.stringify({request:translation.request,result:translation.result}));
    sessionStorage.setItem("forge-suggestion-stage","resume"); location.reload(); return;
  }
  if(scenario==="suggestion-edit-manual") {
    const suggestion=[...document.querySelectorAll(".forge-suggestion")].find(item=>item.textContent.includes("Univers"));
    suggestion?.querySelector(".forge-suggestion-heading .forge-pencil")?.click();
    if(!document.querySelector(".forge-page.forge-manual-open .forge-editor .forge-field")) throw new Error("Manual property editor is not visible in its full-page route");
    const result={scenario,synthetic:true,backend:"RuntimeComposition HTTP",operations:backendEvidence.map(item=>({operation:item.operation,status:item.status})),scope:document.querySelector(".forge-page")?.dataset.forgeScope,noLiveProvider:true};
    document.querySelector("#smoke-result").textContent=JSON.stringify(result);
    document.documentElement.dataset.smokeResult="PASS";
    window.__forgeSmokeResult=result;
    return;
  }
  const result={scenario,synthetic:true,backend:backendMode?"RuntimeComposition HTTP":"browser-only API seam",operations:backendEvidence.map(item=>({operation:item.operation,status:item.status})),assistant:document.querySelector(".forge-assistant")?.innerText||"",preview:document.querySelector(".forge-type-card-message")?.innerText||"",layout:{composer:composerRect.toJSON(),messages:messagesRect.toJSON(),viewport:{width:innerWidth,height:innerHeight}},noLiveProvider:true};
  document.querySelector("#smoke-result").textContent=JSON.stringify(result);
  document.documentElement.dataset.smokeResult="PASS";
  window.__forgeSmokeResult=result;
}
run().catch(error=>{document.documentElement.dataset.smokeResult=`FAIL: ${error.message}`;document.querySelector("#smoke-result").textContent=JSON.stringify({error:error.stack,operations:backendEvidence});window.__forgeSmokeError=error;});
