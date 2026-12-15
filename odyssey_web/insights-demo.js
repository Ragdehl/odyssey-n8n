const labels = {
  en: {bar:"Notes by type",line:"Notes over time",donut:"Share by type",kpi:"Workspace notes",map:"Example places",graph:"Note connections",heatmap:"Activity by day",timeline:"Recorded moments",gantt:"Project schedule",person:"Person",project:"Project",document:"Document",date:"Date",notes:"Notes",north:"North",garden:"Garden",guide:"Field guide",meeting:"Planning",visit:"Visit",partial:"Month known; day unknown",planned:"Planned",actual:"Actual",target:"Target"},
  es: {bar:"Notas por tipo",line:"Notas en el tiempo",donut:"Proporción por tipo",kpi:"Notas del espacio",map:"Lugares de ejemplo",graph:"Conexiones entre notas",heatmap:"Actividad por día",timeline:"Momentos anotados",gantt:"Plan del proyecto",person:"Persona",project:"Proyecto",document:"Documento",date:"Fecha",notes:"Notas",north:"Norte",garden:"Jardín",guide:"Guía de campo",meeting:"Planificación",visit:"Visita",partial:"Mes conocido; día desconocido",planned:"Previsto",actual:"Real",target:"Objetivo"},
  ca: {bar:"Notes per tipus",line:"Notes al llarg del temps",donut:"Proporció per tipus",kpi:"Notes de l'espai",map:"Llocs d'exemple",graph:"Connexions entre notes",heatmap:"Activitat per dia",timeline:"Moments anotats",gantt:"Planificació del projecte",person:"Persona",project:"Projecte",document:"Document",date:"Data",notes:"Notes",north:"Nord",garden:"Jardí",guide:"Guia de camp",meeting:"Planificació",visit:"Visita",partial:"Mes conegut; dia desconegut",planned:"Previst",actual:"Real",target:"Objectiu"},
  fr: {bar:"Notes par type",line:"Notes au fil du temps",donut:"Part par type",kpi:"Notes de l'espace",map:"Lieux fictifs",graph:"Liens entre notes",heatmap:"Activité par jour",timeline:"Moments consignés",gantt:"Calendrier du projet",person:"Personne",project:"Projet",document:"Document",date:"Date",notes:"Notes",north:"Nord",garden:"Jardin",guide:"Guide de terrain",meeting:"Planification",visit:"Visite",partial:"Mois connu ; jour inconnu",planned:"Prévu",actual:"Réel",target:"Objectif"},
};

export function athenaDemoFixtures(formats, language = "en") {
  const l = labels[language] || labels.en;
  const fixtures = {
    bar: {chart:{type:"bar",title:l.bar,x_column:"type",value_column:"count",series_column:null,x_label:l.person,value_label:l.notes,unit:""},columns:["type","count"],rows:[[l.person,4],[l.project,3],[l.document,2]]},
    line: {chart:{type:"line",title:l.line,x_column:"week",value_column:"count",series_column:null,x_label:l.date,value_label:l.notes,unit:""},columns:["week","count"],rows:[["2026-12-01",2],["2026-12-08",4],["2026-12-15",3]]},
    donut: {chart:{type:"donut",title:l.donut,x_column:"type",value_column:"count",series_column:null,x_label:l.person,value_label:l.notes,unit:""},columns:["type","count"],rows:[[l.person,4],[l.project,3],[l.document,2]]},
    kpi: {chart:{type:"kpi",title:l.kpi,x_column:null,value_column:"count",series_column:null,x_label:"",value_label:l.notes,unit:""},columns:["count"],rows:[[9]]},
    map: {chart:{type:"map",demo:true,title:l.map,x_column:"longitude",value_column:"latitude",series_column:null,x_label:"",value_label:"",unit:"",latitude_column:"latitude",longitude_column:"longitude",note_id_column:null,label_column:"place"},columns:["place","latitude","longitude"],rows:[[l.north,48.1,2.1],[l.garden,45.7,4.8]]},
    graph: {chart:{type:"graph",demo:true,title:l.graph,row_kind_column:"kind",node_id_column:"id",node_label_column:"label",node_type_column:"type",source_id_column:"source_id",source_label_column:"source",source_type_column:"source_type",target_id_column:"target_id",target_label_column:"target",target_type_column:"target_type",edge_label_column:"relation",occurrence_count_column:"count",note_id_column:null},columns:["kind","id","label","type","source_id","source","source_type","target_id","target","target_type","relation","count"],rows:[["edge",null,null,null,"demo-a",l.meeting,l.project,"demo-b",l.guide,l.document,"reference",2],["node","demo-c",l.north,l.person,null,null,null,null,null,null,null,null]]},
    heatmap: {chart:{type:"heatmap",mode:"calendar",title:l.heatmap,x_column:"day",value_column:"count"},columns:["day","count"],rows:[["2026-12-01",0],["2026-12-03",3],["2026-12-05",1]]},
    timeline: {chart:{type:"timeline",title:l.timeline,x_column:"date",label_column:"event"},columns:["date","event"],rows:[["2026-12",l.partial],["2026-12-03",l.visit]]},
    gantt: {chart:{type:"gantt",demo:true,title:l.gantt,x_column:"task",value_label:l.planned,y_label:l.actual,start_date_column:"planned_start",end_date_column:"planned_end",actual_start_column:"actual_start",actual_end_column:"actual_end",note_id_column:"task_id",dependency_column:"depends_on"},columns:["task_id","task","planned_start","planned_end","actual_start","actual_end","depends_on"],rows:[["demo-task-a",l.meeting,"2026-12-01","2026-12-10","2026-12-02","2026-12-12",null],["demo-task-b",l.visit,"2026-12-08","2026-12-16",null,null,"demo-task-a"],["demo-task-c",l.guide,null,"2026-12-20",null,null,"missing-task"]]},
  };
  return [...new Set(formats)].filter(format=>Object.hasOwn(fixtures,format)).map(format=>fixtures[format]);
}
import {renderInsightsChart} from "./insights-chart.js";

export function renderAthenaDemos(formats, translate, language = "en") {
  const fixtures = athenaDemoFixtures(formats, language);
  if (!fixtures.length) return null;
  const headings = {es:"Ejemplos ficticios",ca:"Exemples ficticis",fr:"Exemples fictifs",en:"Fictional examples"};
  const section = document.createElement("section"); section.className = "athena-visualization-demos";
  const heading = document.createElement("p"); heading.className = "athena-demo-heading"; heading.textContent = headings[language] || headings.en; section.append(heading);
  for (const fixture of fixtures) section.append(renderInsightsChart(fixture, translate));
  return section;
}
