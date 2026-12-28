"use strict";
const dictionaries=$("dictionarySource"),equivalents=$("dictionaryExpand");
let lexicons=[],lexLoading;
const dictNotes={
  usp:"Acesso externo. O DELPo da USP não forneceu um índice local.",
  faria:"Consulta enviada ao site de Ernesto Faria. O Lírio Católico também oferece essa obra.",
  ittb:"Exemplos do Index Thomisticus Treebank, um recorte do corpus de Tomás de Aquino.",
  politica:"Texto extraído por OCR. Confira citações na digitalização original.",
  dtc:"Wikisource em francês · descoberta por tomo.",
  nova:"Verbetes em HTML e PDF, conforme a edição publicada pela NOVA.",
  enc:"Índice bilíngue. Mostra prévias até a chegada do texto.",
  kai:"Dados do Wikcionário em português extraídos pelo Kaikki · CC BY-SA.",
  novo:"Edição histórica de Cândido de Figueiredo, com a grafia original.",
  aberto:"Outra edição da obra de Cândido de Figueiredo. A busca geral reúne as definições iguais.",
};
function progress(d){
  return d.queued ? fmt(d.offline)+" de "+fmt(d.queued)+" páginas offline" : "";
}
function describeDictionary(){
  const src=lexicons.find(d=>d.id===dictionaries.value);
  equivalents.disabled=$("definitionMode").checked||src?.id==="faria"||src?.id==="usp";
  $("dictionaryInfo").textContent=src?((progress(src)?progress(src)+" · ":"")+(src.n?fmt(src.n)+" entradas · ":"")+(dictNotes[src.id]||
    (["mario","lat","aulete"].includes(src.id)?"Verbetes pendentes podem ser lidos.":src.area+" · "+src.lang))):
    "Busca local por verbete · "+fmt(lexicons.filter(d=>d.n).length)+" índices. Selecione uma fonte para consultas específicas.";
}
async function loadDictionaries(){
  if(lexicons.length){describeDictionary();return;}
  try{
    lexLoading??=api("/dicionarios");
    const data=await lexLoading;
    if(lexicons.length)return;
    lexicons=data;
    for(const d of data)dictionaries.append(new Option(d.name+" · "+d.lang+(!d.n?d.id==="usp"?" · externo":" · Externo":""),d.id));
    describeDictionary();
  }catch(e){lexLoading=null;$("dictionaryInfo").textContent=e.message;}
}
$("definitionMode").onchange=()=>{
  describeDictionary();
  if(currentText())search();
};
dictionaries.onchange=equivalents.onchange=()=>{describeDictionary();if(currentText())search();};
$("dictionaryAbout").onclick=async()=>{
  const id=show("Fontes do dicionário","dictSources");
  await loadDictionaries();
  try{lexicons=await api("/dicionarios");describeDictionary();}catch{}
  if(id!==modalId)return;
  body.append(el("p","Os índices são pesquisados neste computador. Os links abrem o site no navegador. Consultas externas usam o modo de rede configurado.","note"));
  for(const d of lexicons){
    const card=el("article"),meta=el("small",[d.area,d.lang,d.n?fmt(d.n)+" entradas":d.id==="usp"?"Externo":"Externo"].join(" · "));
    card.append(meta,el("h3",d.name));
    if(d.queued)card.append(el("p",progress(d)));
    if(dictNotes[d.id])card.append(el("p",dictNotes[d.id]));
    const select=shortButton("Selecionar",()=>{modal.close();dictionaries.value=d.id;dictionaries.onchange();$("q").focus();});
    card.append(line(select,link("Fonte ↗",d.url)));
    body.append(card);
  }
  body.append(el("small","Dados e edições digitais"));
  for(const [name,url] of [
    ["Wikcionário · Kaikki","https://kaikki.org/ptwiktionary/"],["CC BY-SA","https://creativecommons.org/licenses/by-sa/4.0/"],
    ["Perseus · Lewis & Short","https://github.com/PerseusDL/lexica"],["LSJ · G. Celano","https://github.com/gcelano/LSJ_GreekUnicode"],
    ["Du Cange · CCeH","https://github.com/cceh/kosh_data/tree/master/ducange"],["Index Thomisticus Treebank","https://github.com/UniversalDependencies/UD_Latin-ITTB"],
    ["Dicionário Aberto","https://github.com/ambs/Dicionario-Aberto"]])body.append("  ",link(name,url));
};
function dictionaryCard(r){
  const card=el("article","","dictEntry");
  const meta=el("div",[r.name,r.lang,r.label,r.match==="definition"?"Na definição":"",r.offline?"Offline":r.src==="enc"?"Prévia":"",r.match==="translated"?"Equivalente":r.match==="prefix"?"Começa com":""].filter(Boolean).join(" · "),"meta");
  const title=el("h2",r.title),text=el("p",r.body),actions=line();
  const ext=link(r.label==="PDF"?"Abrir PDF ↗":r.src==="politica"?"Conferir digitalização ↗":r.body||r.remote?"Fonte ↗":"Abrir verbete ↗",r.url);
  if(r.remote||r.expand||r.body.length>300){
    let loaded=r.remote||r.expand?null:r.body,expanded=false;
    const label=r.remote?"Ler":"Ler mais";
    const toggle=shortButton(label,async()=>{
      if(!loaded){
        toggle.disabled=true;toggle.textContent="Carregando…";
        try{loaded=(await api("/dicionarios/"+r.id)).body;}
        catch(e){text.textContent=e.message;toggle.textContent="Tentar novamente";return;}
        finally{toggle.disabled=false;}
      }
      expanded=!expanded;
      text.textContent=expanded?loaded:r.body.slice(0,265)+(r.body.length>265?"…":"");
      toggle.textContent=expanded?"Recolher":label;
      if(!expanded)card.scrollIntoView({block:"nearest"});
    });
    actions.append(toggle);
    if(r.body.length>300)text.textContent=r.body.slice(0,265)+"…";
  }
  actions.append(ext);
  if(r.offline&&["dtc","nova"].includes(r.src))actions.append(link("CC BY-SA 4.0 · salvo exceções ↗","https://creativecommons.org/licenses/by-sa/4.0/"));
  if(r.edition)actions.append(link("Outra edição ↗",r.edition));
  card.append(meta,title,text,actions);
  return card;
}
async function dictionarySearch(id,q,num){
  $("order").hidden=true;
  const source=dictionaries.value;
  $("state").textContent=source==="faria"?"Consultando Ernesto Faria…":"Consultando os índices locais…";
  if($("definitionMode").checked&&["usp","faria"].includes(source)){$("state").textContent="Esta fonte só permite consulta externa. Selecione uma fonte local.";return;}
  if(source==="usp"){
    $("state").textContent="O DELPo está disponível somente no site da USP.";
    $("results").append(link("Abrir o Dicionário Etimológico da USP ↗",lexicons.find(x=>x.id==="usp").url));return;
  }
  const result=await api("/buscar",{profile:"dictionary",boost:true,q,source,page:num,definitions:$("definitionMode").checked,equivalents:equivalents.checked,language:$("lang").value});
  if(id!==turn)return;
  const n=result.candidates||0;
  $("state").textContent=n?fmt(n)+(n===1?" resultado":" resultados")+(source==="faria"?" · Externo":" · Índice local"):"Nenhum verbete encontrado. Tente outra grafia ou fonte.";
  if($("definitionMode").checked)$("state").textContent=result.warning||(n?n+" nesta página · Texto integral offline · Use aspas para uma frase exata":"Nenhuma definição com esses termos.");
  if(result.translations.length){
    const panel=$("sourceLinks");
    panel.replaceChildren(el("small","Equivalentes possíveis"));
    for(const t of result.translations)panel.append(shortButton(t.lang+" · "+t.word,()=>{$("q").value=t.word;search();}));
    panel.hidden=false;
  }
  $("results").replaceChildren(...result.rows.map(dictionaryCard));
  $("pages").hidden=!result.more&&num===1;
  $("back").disabled=num<=1;$("next").disabled=!result.more||num>=50;
  $("number").textContent="Página "+num;
}
