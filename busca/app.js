"use strict";
const $ = id => document.getElementById(id);
function el(tag,text="",cls=""){
  const node=document.createElement(tag); node.textContent=text;node.className=cls;return node;
}
function button(text,run,cls=""){
  const b=el("button",text,cls);b.type="button";b.onclick=run;return b;
}
function link(text,url){
  const a=el("a",text);a.href=url;a.rel="noreferrer noopener";a.target="_blank";return a;
}
const host=url=>new URL(url).hostname.replace(/^www\./,"");
let profile="web",page=1,turn=0,evidence,lastQuery="",rows=[],alternatives=[],modalId=0,timer,photo=-1;
async function api(path,data){
  const options={credentials:"omit",redirect:"error",cache:"no-store"};
  if(data!==undefined)Object.assign(options,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
  const response=await fetch(path,options);
  const result=await response.json();
  if(!response.ok)throw new Error(typeof result.detail==="string"?result.detail:"Não foi possível completar a consulta.");
  return result;
}
const modal=$("modal"),body=$("dialogBody");
function show(title,cls=""){
  $("dialogTitle").textContent=title;
  clearTimeout(timer);photo=-1;modal.className=cls;body.replaceChildren();
  if(!modal.open)modal.showModal();
  modal.scrollTop=0;return ++modalId;
}
$("close").onclick=()=>modal.close();
modal.onclose=()=>{modalId++;clearTimeout(timer);photo=-1;body.replaceChildren();};
modal.addEventListener("click",e=>{if(e.target===modal)modal.close();});
function details(row){return [...new Set([row.source||host(row.url),row.engines?.join(" + ")||row.engine,row.published,row.size].filter(Boolean))].join(" · ");}
function read(row){return openStudy(row);}
function preview(row,large=false,onFail){
  const im=el("img");im.alt=row.title;im.loading=large?"eager":"lazy";im.decoding="async";
  const missing=()=>{
    if(onFail&&im.isConnected&&alternatives.length&&onFail())return;
    im.replaceWith(el("span","Prévia indisponível","missing"));
  };
  if(large&&row.large!==row.preview){
    const full=new Image();full.alt=row.title;
    let failed=false,fullFailed=false;
    full.onload=()=>{if(im.isConnected)im.replaceWith(full);};
    full.onerror=()=>{fullFailed=true;if(failed)missing();};
    im.onerror=()=>{failed=true;if(fullFailed)missing();};
    full.src=row.large;
  }else{
    im.onerror=()=>{
      if(!im.isConnected)return;
      if(!im.dataset.retried&&row.preview!==row.large){
        im.dataset.retried="1";im.src=row.large;
      }else missing();
    };
  }
  im.src=row.preview;
  return im;
}
function gallery(n){
  const i=(n+rows.length)%rows.length,row=rows[i];
  show("Imagens  ·  "+(i+1)+" / "+rows.length,"gallery");photo=i;
  const box=el("div","","picture");box.append(preview(row,true));
  const nav=el("div","","actions");
  nav.append(button("← Anterior",()=>gallery(i-1)),button("Próxima →",()=>gallery(i+1)));
  const links=el("div","","actions");links.append(link("Página de origem ↗",row.url),link("Imagem original ↗",row.image));
  body.append(box,el("h2",row.title),el("small",details(row)),links,star({...row,url:row.image}),nav);
}
const filterIds=["workSite","edition","workAuthor","workBook"];
let collection=[], pendingCollection;
const editionNames={pt:"Português",en:"Inglês",la:"Latim",fr:"Francês",de:"Alemão",es:"Espanhol",it:"Italiano",outro:"Outro"};
function refreshChoices(id,label,pairs){
  const field=$(id), selected=field.value;
  const options=[...new Map(pairs)].sort((a,b)=>a[1].localeCompare(b[1],"pt-BR"));
  field.replaceChildren(new Option(label,""),...options.map(([value,name])=>new Option(name,value)));
  if(options.some(([value])=>value===selected))field.value=selected;
}
let workMode="books";
function setWorkMode(mode){
  workMode=mode;
  $("byBooks").setAttribute("aria-pressed",mode==="books");
  $("byPassages").setAttribute("aria-pressed",mode==="global");
  $("modeHelp").textContent=$("workBook").value?"Busca dentro da obra selecionada.":mode==="books"?"Abra um livro para ver o sumário completo.":"Veja os trechos de todas as obras selecionadas.";
  if(profile==="works")$("q").placeholder=mode==="books"&&!$("workBook").value?"Título, autor ou assunto · Ex. Hoppe e Rothbard":"Termo, frase ou referência · Ex. ST.II-II.Q118.A1";
}
for(const [id,mode] of [["byBooks","books"],["byPassages","global"]]){
  $(id).onclick=()=>{
    setWorkMode(mode);
    if(currentText()||filterIds.some(k=>$(k).value)||hasAdvanced())search();
  };
}
function workParams(){
  return profile==="works"?{advanced:advancedFilters(),author:$("workAuthor").value,book:$("workBook").value,edition:$("edition").value}:{};
}
function adjustFilters(){
  const site=$("workSite").value,lang=$("edition").value;
  const chosen=refreshScope();
  let available=collection.filter(r=>(!chosen.length||chosen.includes(r.site))&&(!site||r.site===site)&&(!lang||r.lang===lang));
  function fill(id,label,field){
    const select=$(id),before=select.value;
    const names=[...new Set(available.map(r=>r[field]).filter(Boolean))].sort((a,b)=>a.localeCompare(b,"pt-BR"));
    if(field==="book"&&available.some(r=>r.site==="aq"&&r.book.startsWith("Suma Teológica · ")))names.unshift("Suma Teológica");
    const editions=new Map();
    if(field==="book"){
      for(const r of available)editions.set(r.book.toLocaleLowerCase("pt-BR"),(editions.get(r.book.toLocaleLowerCase("pt-BR"))||[]).concat(r));
      names.sort((a,b)=>a.localeCompare(b,"pt-BR",{sensitivity:"base"})||Number(available.some(x=>x.book===b&&x.site==="aq"))-Number(available.some(x=>x.book===a&&x.site==="aq")));
    }
    select.replaceChildren(new Option(label,""),...names.map(n=>{
      const same=editions.get(n.toLocaleLowerCase("pt-BR"))||[];
      const labels=[...new Set(same.filter(x=>x.book===n).map(x=>x.source))];
      return new Option(same.length>1?n+" · "+labels.join(", "):n,n);
    }));
    if(names.includes(before))select.value=before;
    if(select.value)available=available.filter(r=>r[field]===select.value||
      (field==="book"&&select.value==="Suma Teológica"&&r.site==="aq"&&r.book.startsWith("Suma Teológica · ")));
  }
  fill("workAuthor","Todos os autores","author");
  fill("workBook","Todas as obras","book");setWorkMode(workMode);
  const total=available.reduce((sum,r)=>sum+r.n,0);
  const books=available.length;
  if(books&&available.every(r=>r.site==="biblia")){
    const chapters=available.reduce((n,x)=>n+x.chapters,0);
    $("workCount").textContent=books+(books===1?" livro":" livros")+" · "+total.toLocaleString("pt-BR")+" de "+chapters.toLocaleString("pt-BR")+" capítulos no leitor local. Escolha um livro ou digite uma referência, como Jo 3,16.";
    return;
  }
  $("workCount").textContent=books+(books===1?" obra · ":" obras · ")+total.toLocaleString("pt-BR")+(total===1?" seção":" seções")+" no índice local · Pesquise um termo ou escolha uma obra para ler.";
}
async function loadWorks(background=false){
  try{
    pendingCollection??=api("/obras").finally(()=>{pendingCollection=null;});
    const updated=await pendingCollection;
    if(collection.length && JSON.stringify(collection)===JSON.stringify(updated)){
      if(!background)adjustFilters();
      return;
    }
    collection=updated;
    refreshChoices("workSite","Todas as bibliotecas",collection.map(r=>[r.site,r.source]));
    refreshChoices("edition","Todos os idiomas",collection.map(r=>[r.lang,editionNames[r.lang]||r.lang]));
    adjustFilters();
  }catch{$("workCount").textContent="Índice indisponível.";}
}
function pollWorks(){
  if(profile==="works"&&!document.hidden)loadWorks(true);
}
document.addEventListener("visibilitychange",pollWorks);
setInterval(pollWorks,30000);
for(const id of filterIds)$(id).onchange=()=>{
  if(id!=="workBook")$("workBook").value="";
  if(id==="workSite")$("scopeList").querySelectorAll("input").forEach(b=>b.checked=false);
  if(id==="workSite"||id==="edition")$("workAuthor").value="";
  adjustFilters();
  if($("q").value.trim()||filterIds.some(k=>$(k).value))search();
  else document.querySelector('[data-profile="works"]').click();
};
function highlight(node,text,marks,offset=0){
  const words=new Set(marks);
  let start=0,nearest=null,distance=Infinity;
  for(const m of text.matchAll(/[\p{L}\p{N}]+/gu)){
    if(!words.has(m[0].toLowerCase().normalize("NFD").replace(/\p{M}/gu,"")))continue;
    const mark=el("mark",m[0]);
    node.append(text.slice(start,m.index),mark);
    start=m.index+m[0].length;
    const delta=m.index>=offset?m.index-offset:offset-m.index+120;
    if(delta<distance){distance=delta;nearest=mark;}
  }
  node.append(text.slice(start));
  return nearest;
}
function readSection(row){return openStudy(row);}
function render(row,i){
  const item=renderResult(row,i);
  if(profile!=="images"&&!row.volume){
    const meta=item.querySelector(".meta")||item;
    const tools=el("div","","actions");
    if(meta.lastElementChild?.matches("button,.actions"))tools.append(meta.lastElementChild);
    tools.append(star(row));meta.append(tools);
  }
  return item;
}
function renderResult(row,i){
  if(row.volume)return volumeResult(row);
  if(row.external_bible){
    const item=el("article","","passage"),title=el("h2");
    title.append(link(row.title+" ↗",row.url));
    item.append(el("small",row.source+" · Leitura no site"),title,el("p",row.snippet));
    return item;
  }
  if(row.section){
    const article=el("article","","passage");article.id="fonte-"+(i+1);
    const label=[row.relation,row.target,row.source,row.ref||row.kind,editionNames[row.language]||row.language,...(row.concepts||[]),...(row.roles||[])].filter(Boolean).join(" · ");
    const meta=el("div","","meta");
    meta.append(el("span","["+(i+1)+"] "+label),button("Ler trecho",()=>readSection(row),"read"));
    const title=el("h2");title.append(button(row.title,()=>readSection(row),"chapter"));
    const excerpt=el("p");highlight(excerpt,row.snippet,row.marks);
    const source=row.url?link(row.kind==="PDF"?"Abrir PDF ↗":row.kind==="EPUB"?"Livro original ↗":"Abrir fonte ↗",row.url):el("span","Acervo local");
    if(!row.url&&row.kind==="PDF"&&row.section){
      const page=row.title.match(/p[áa]gina\s+(\d+)/i)?.[1]||1;
      source.replaceChildren(link("PDF · página "+page,"/original/"+row.section+"#page="+page));
    }
    const credit=el("div","","meta");credit.append(el("small",row.book+" · "+row.author),source);
    const choose=el("label","","sourcePick"),pick=el("input");
    pick.type="checkbox";pick.value=i;pick.className="forQwen";
    pick.onchange=()=>{
      if(document.querySelectorAll(".forQwen:checked").length>6){pick.checked=false;choose.title="Máximo de seis fontes";return;}
      updateConsult();
    };
    choose.append(pick," Usar no Qwen");
    const foot=line(choose,shortButton("Conexões",()=>showGraph("",row)));
    if(row.card)foot.append(shortButton("Ficha e edições",()=>catalogCards(row.card)));
    if(row.role&&row.role!=="texto")foot.append(el("small",({notas:"Notas",sumario:"Sumário",indice:"Índice"})[row.role]));
    if(row.notes)foot.append(el("small",row.notes+" possíveis notas"));
    article.append(meta,title,credit,excerpt,foot);return article;
  }
  if(profile==="images"){
    const id=turn,tile=button("",()=>gallery(i),"tile");
    const box=el("div","","picture");box.append(preview(row,false,()=>{
      if(turn!==id||photo===i||rows[i]!==row)return;
      rows[i]=alternatives.shift();tile.replaceWith(render(rows[i],i));return true;
    }));
    tile.append(box,el("strong",row.title),el("small",host(row.url)));return tile;
  }
  const item=el("article");item.id="fonte-"+(i+1);
  const meta=el("div","","meta");meta.append(el("span","["+(i+1)+"]  "+details(row)),button("Ler página",()=>read(row),"read"));
  if(profile==="papers"&&row.sci_hub){
    const tools=el("div","","actions");
    const access=link("Sci-Hub ↗",row.sci_hub);access.className="read";
    access.title="Consultar o DOI "+row.doi+" no Sci-Hub";
    tools.append(access,meta.lastElementChild);meta.append(tools);
  }
  const title=el("h2");title.append(link(row.title,row.url));
  if(profile==="books"){
    item.className="book";
    const cover=link("",row.url);
    cover.className="bookCover";
    cover.setAttribute("aria-label","Abrir "+row.title);
    const fallback=el("span",row.title.trim().slice(0,1).toUpperCase());
    fallback.setAttribute("aria-hidden","true");cover.append(fallback);
    if(row.preview){
      const im=el("img");im.alt="";im.loading="lazy";im.decoding="async";
      im.onerror=()=>im.remove();im.src=row.preview;cover.append(im);
    }
    const body=el("div","","bookBody");
    body.append(meta,title);
    if(row.author)body.append(el("p",row.author,"bookAuthor"));
    if(row.meta)body.append(el("small",row.meta));
    if(!row.author&&!row.meta&&row.snippet)body.append(el("p",row.snippet));
    body.append(el("div",row.access,"bookAccess"));
    if(row.indexed)body.append(button("Ler em Obras",async()=>{
      await loadWorks();
      $("resetAdvanced").click();
      if(row.library)$("workSite").value=row.library;
      adjustFilters();
      $("workBook").value=row.indexed;
      if(!$("workBook").value)return;
      $("q").value="";
      document.querySelector('[data-profile="works"]').click();
      window.scrollTo(0,0);
    },"read"));
    item.append(cover,body);return item;
  }
  item.append(meta,title,el("p",row.snippet));return item;
}
function videoCard(row){
  const card=el("article","","videoCard"),poster=link("",row.url),img=el("img");
  img.loading="lazy";img.src=row.preview;img.alt="";img.onerror=()=>img.hidden=true;
  poster.setAttribute("aria-label","Abrir no YouTube · "+row.title);
  poster.append(img,el("span",row.duration||"▶"));
  const info=el("div"),heading=el("h2");
  heading.append(link(row.title,row.url));
  info.append(heading,el("small",row.channel+" · YouTube ↗"));
  if(row.snippet)info.append(el("p",row.snippet));
  card.append(poster,info,star(row));return card;
}
function rssOnly(){return profile==="news"&&$("newsSource").value==="vnews";}
function currentText(){return $("q").value.trim()||(rssOnly()?"*":"");}
async function search(num=1,refresh=false){
  const q=currentText()||(profile==="works"&&(filterIds.some(k=>$(k).value)||hasAdvanced())?"*":"");
  if(!q){$("q").focus();return;}
  const id=++turn,isImage=profile==="images",semantic=!isImage&&$("order").value==="semantic";
  overviewAbort?.abort();handoffKey="";studyHistory=[];
  lastQuery=q;page=num;rows=[];alternatives=[];evidence=null;
  document.body.classList.add("active");
  document.body.classList.toggle("images",isImage);
  window.scrollTo(0,0);
  $("results").replaceChildren();
  $("tools").hidden=false;$("connections").hidden=true;$("order").hidden=isImage||profile==="videos"||profile==="all";$("refresh").disabled=true;
  $("sourceLinks").hidden=$("academic").hidden=true;
  $("state").textContent=profile==="works"?"Pesquisando no acervo local…":profile==="books"?"Consultando catálogos de livros…":profile==="papers"?"Selecionando artigos e consultando fontes…":semantic?"Buscando e ordenando com Nomic…":"Consultando o SearXNG…";
  $("assistant").hidden=$("pages").hidden=true;
  $("ask").disabled=false;$("ask").textContent="Analisar pesquisa";
  $("follow").hidden=true;$("moreQuery").value="";discussion="";
  $("answer").replaceChildren();
  const start=performance.now();
  try{
    if(["works","all","dictionary"].includes(profile)&&q!=="*")relatedBar(id,q).catch(()=>{});
    if(profile==="all"){await unified(id,q,refresh);return;}
    if(profile==="dictionary"){await dictionarySearch(id,q,num);return;}
    const queryBody={q,profile,priority:$("themePriority").checked,language:$("lang").value,page,semantic,refresh,comments:$("connectBible").checked,...workParams(),source:profile==="works"?$("workSite").value:profile==="papers"?$("paperSource").value:profile==="books"?$("bookSource").value:profile==="news"?$("newsSource").value:""};
    const result=profile==="web"?await streamOverview(queryBody,null,id,null):await api("/buscar",queryBody);
    if(id!==turn)return;
    if(profile==="videos"){
      rows=result.rows;
      $("results").replaceChildren(...rows.map(videoCard));
      $("state").textContent=result.warning||(rows.length?rows.length+" vídeos · Busca e miniaturas · Reprodução no YouTube":"Nenhum vídeo encontrado.");
      $("pages").hidden=!rows.length&&page===1;$("back").disabled=page===1;$("next").disabled=!result.more||page>=50;
      $("number").textContent="Página "+page;return;
    }
    handoffKey=result.study_key||"";$("sendStudy").disabled=!handoffKey;rows=result.rows;alternatives=result.alternatives||[];evidence=result.evidence;
    const cards=rows.map(render);
    if(result.visible<cards.length){
      const extra=el("details","","extraSites"),grid=el("div");
      const rest=cards.splice(result.visible);
      grid.append(...rest);
      extra.append(el("summary","Mostrar mais "+rest.length+" de sites já exibidos"),grid);
      cards.push(extra);
    }
    $("results").replaceChildren(...cards);updateConsult();
    const latency=((performance.now()-start)/1000).toFixed(1).replace(".",",")+" s";
    const replies=Object.values(result.observations||{});
    const coverage=replies.length?replies.filter(x=>x==="Respondeu").length+"/"+replies.length+" motores com resultados":null;
    $("state").textContent=rows.length?[rows.length+(isImage?(rows.length===1?" imagem":" imagens"):(rows.length===1?" resultado":" resultados")),coverage,result.cached?"Cache local":null,result.ranked?"Nomic · "+result.candidates+" classificados":null,latency,result.warning].filter(Boolean).join(" · "):"Sem resultados disponíveis. Confira os motores ou tente outro idioma.";
    if(rssOnly()&&!rows.length)$("state").textContent=result.warning||"Nenhuma correspondência nas notícias recentes do Vaticano.";
    if(profile==="papers"&&$("paperSource").value==="vaticano"&&!rows.length)$("state").textContent="Nenhum documento ou parágrafo correspondente.";
    if(profile==="works"&&!rows.length)$("state").textContent=$("workSite").value==="biblia"?"Nenhuma passagem no texto já baixado. Tente uma referência, como Jo 3,16.":"Nenhuma passagem encontrada. Tente menos termos ou ajuste os filtros.";
    if(result.subject?.topic){
      const tag=result.subject;
      $("state").textContent+=" · "+tag.topic+(tag.inferred?" (Nomic)":"")+(tag.local?" · "+tag.local+" do índice local":"");
    }
    if(result.books){
      if(!rows.length)$("state").textContent=result.books.warning||(result.books.isbn?"Nenhuma edição encontrada para este ISBN. Tente Todas as fontes de livros.":"Sem livros correspondentes. Tente outro título, autor ou catálogo.");
      if(result.books.partial)$("state").textContent+=" · Busca parcial";
    }
    const translation=result.translation;
    if(profile==="works"&&(translation?.english||translation?.warning)){
      $("academic").textContent=translation.warning||("Também em inglês · “"+translation.english+"” · "+translation.method+" local");
      $("academic").hidden=false;
    }
    if(translation?.equivalents){
      $("academic").textContent=[$("academic").hidden?"":$("academic").textContent,...Object.entries(translation.equivalents).map(([lang,t])=>lang.toUpperCase()+" · "+t)].filter(Boolean).join(" · ");
      $("academic").hidden=false;
    }
    const info=result.academic;
    const paths=info?.links||result.books?.links||[];
    if(paths.length){
      const links=$("sourceLinks");
      links.replaceChildren(el("small",info?.doi?"Consultar DOI":"Pesquisar no site"));
      for(const [label,url] of paths){
        const a=link(label+" ↗",url);a.className="read";links.append(a);
      }
      links.hidden=false;
    }
    if(info?.doi){
      $("state").textContent="DOI · "+info.doi;
    }else if(info){
      if(!rows.length&&$("paperSource").value!=="vaticano")$("state").textContent=result.candidates?"Fim dos artigos selecionados.":replies.includes("Respondeu")?"Sem artigos com os termos centrais. Tente uma consulta mais curta.":"Os motores não devolveram artigos. Confira o painel Motores.";
      const selection=result.candidates===1?"1 link selecionado":result.candidates+" links selecionados";
      const summary=[selection,info.english?"Em inglês “"+info.english+"”"+(info.method?" ("+info.method+")":""):null,
        info.author.length?"Sobrenome obrigatório · "+info.author.map(a=>a[0].toUpperCase()+a.slice(1)).join(", "):null,
        info.reserve?"Reservas consultadas":null,info.partial?"Busca parcial":null,info.warning];
      $("academic").textContent=summary.filter(Boolean).join(" · ");
      $("academic").hidden=false;
    }
    if(profile==="papers"&&$("paperSource").value==="fc"&&!rows.length)$("state").textContent="Nenhum artigo com esses termos no catálogo do FreeCapitalists.";
    const volumes=rows[0]?.volume;
    if(volumes)$("state").textContent=fmt(result.candidates)+(result.candidates===1?" livro":" livros")+" · "+latency+(result.ranked?" · Nomic":"");
    $("assistant").hidden=isImage||!rows.length||volumes||rows.every(x=>x.external_bible||!x.snippet?.trim()||x.snippet===x.title);
    $("ask").disabled=!JSON.parse(evidence?.text||"{}").fontes?.some(x=>x.trecho?.trim()&&x.trecho!==x.título);
    $("aiInfo").textContent=rows.length===1?"Análise local de uma fonte":"Análise local de até "+Math.min(6,rows.length)+" fontes";
    scheduleOverview(id);
    $("pages").hidden=!rows.length&&page===1;
    $("back").disabled=page<=1;$("next").disabled=!rows.length||page>=50||result.more===false;
    $("number").textContent="Página "+page+((info||result.books||profile==="works")&&result.candidates?" de "+Math.ceil(result.candidates/18):"");
  }catch(e){if(id===turn)$("state").textContent=e.message;}
  finally{if(id===turn)$("refresh").disabled=false;}
}
$("search").onsubmit=e=>{e.preventDefault();search();};
document.querySelectorAll("[data-profile]").forEach(btn=>btn.onclick=()=>{
  profile=btn.dataset.profile;
  $("connections").hidden=true;
  $("allFilters").hidden=profile!=="all";
  $("connectionOptions").hidden=!["all","works"].includes(profile);
  $("dictionaryFilters").hidden=profile!=="dictionary";
  if(profile==="dictionary")loadDictionaries();
  $("workFilters").hidden=profile!=="works";
  $("newsSource").hidden=profile!=="news";
  $("q").required=profile!=="works"&&!rssOnly();
  if(profile==="works")loadWorks();
  $("paperSource").hidden=profile!=="papers";
  $("bookSource").hidden=profile!=="books";
  $("q").placeholder=profile==="works"?"Termo, autor ou referência · Ex. ST.II-II.Q118.A1":profile==="books"?"Título, autor ou ISBN":profile==="papers"?"Assunto, autor ou DOI":"Pesquisar pelo SearXNG";
  if(profile==="works")setWorkMode(workMode);
  if(profile==="videos")$("q").placeholder="Pesquisar vídeos no YouTube";
  if(profile==="dictionary")$("q").placeholder="Pesquisar verbete · justiça, essentia, λόγος…";
  document.querySelectorAll("[data-profile]").forEach(b=>b.setAttribute("aria-pressed",String(btn===b)));
  if(currentText()||(profile==="works"&&filterIds.some(k=>$(k).value)))search();
  else{turn++;document.body.classList.remove("active","images");$("sourceLinks").hidden=$("academic").hidden=$("tools").hidden=$("assistant").hidden=$("pages").hidden=true;$("results").replaceChildren();$("q").focus();}
});
$("themePriority").onchange=$("onlyLocal").onchange=$("connectBible").onchange=()=>{if(currentText())search();};
$("newsSource").onchange=()=>document.querySelector('[data-profile="news"]').click();
$("bookSource").onchange=$("paperSource").onchange=$("lang").onchange=()=>{if($("q").value.trim())search();};
$("order").onchange=()=>search(lastQuery===currentText()?page:1);
$("refresh").onclick=()=>search(lastQuery===currentText()?page:1,true);
$("next").onclick=()=>search(lastQuery===currentText()?page+1:1);
$("back").onclick=()=>search(lastQuery===currentText()?page-1:1);
document.addEventListener("keydown",e=>{
  if(document.querySelector(".popup[open]"))return;
  if(modal.open){
    if(photo>=0&&["ArrowLeft","ArrowRight"].includes(e.key))gallery(photo+(e.key==="ArrowRight"?1:-1));
    return;
  }
  if(e.key==="/"&&document.activeElement!==$("q")&&!e.ctrlKey&&!e.metaKey&&!e.altKey){e.preventDefault();$("q").select();}
});
let discussion="",overviewId=0,overviewAbort=null,studyHistory=[],handoffKey="";
async function streamOverview(data,reply,id,requestId){
  overviewAbort?.abort();overviewAbort=new AbortController();
  const response=await fetch(reply?"/resumir/fluxo":"/buscar/fluxo",{method:"POST",redirect:"error",credentials:"omit",headers:{"Content-Type":"application/json"},body:JSON.stringify(data),signal:overviewAbort.signal});
  if(!response.ok)throw new Error("Não foi possível iniciar a síntese. Atualize a pesquisa.");
  const reader=response.body.getReader(),decoder=new TextDecoder();
  let buffer="",text="",firstPreview=true;
  while(true){
    const {value,done}=await reader.read();
    if(done)throw new Error("Resposta interrompida.");
    if(id!==turn||reply&&requestId!==overviewId){await reader.cancel();return;}
    buffer+=decoder.decode(value,{stream:true});
    const lines=buffer.split("\n");buffer=lines.pop();
    for(const line of lines){
      if(!line.trim())continue;
      const part=JSON.parse(line);
      if(part.error)throw new Error(part.error);
      if(part.preview&&firstPreview){
        firstPreview=false;
        $("state").textContent="Primeiras fontes · concluindo a seleção…";
        $("results").replaceChildren(...part.preview.map(row=>{
          const card=el("article"),head=el("h2");head.append(link(row.title,row.url));
          card.append(head,el("p",row.snippet));return card;
        }));
      }
      if(part.delta){text+=part.delta;reply.textContent=text;}
      if(part.result)return part.result;
    }
  }
}
$("sendStudy").onclick=async()=>{
  const key=handoffKey;
  if(!key)return;
  try{
    const selected=[...document.querySelectorAll(".forQwen:checked")].map(x=>Number(x.value)+1);
    const info=await api("/continuar",{key,selected,history:studyHistory.slice(-6),style:$("studyStyle").value});
    if(key===handoffKey)$("aiInfo").textContent=info.count+" fontes prontas. Abra o app e clique em Receber pesquisa em até 15 minutos.";
  }catch(e){$("aiInfo").textContent=e.message;}
};
$("moreSearch").onclick=async()=>{
  const question=$("moreQuery").value.trim(),id=turn;
  if(!question){$("moreQuery").focus();return;}
  try{
    const next=await api("/desdobrar",{q:lastQuery,question,profile});
    if(id!==turn)return;
    if(profile==="works"&&(next.author||next.book)){
      if(next.author){
        $("workAuthor").value=next.author;
        if(!$("workAuthor").value)throw new Error("Autor fora dos filtros atuais. Confira a biblioteca e o idioma.");
        adjustFilters();
      }
      $("workBook").value=next.book||"";
      setWorkMode("global");
    }
    $("q").value=next.q;
    await search(1,true);
  }catch(e){$("aiInfo").textContent=e.message;}
};
try{$("autoOverview").checked=localStorage.getItem("autoOverview")!=="off";}catch{}
$("autoOverview").onchange=()=>{
  try{localStorage.setItem("autoOverview",$("autoOverview").checked?"on":"off");}catch{}
};
function scheduleOverview(id){
  if(profile!=="web"||page!==1||$("assistant").hidden||$("ask").disabled)return;
  setTimeout(async()=>{
    if(id===turn&&$("autoOverview").checked&&!$("answer").childNodes.length&&!$("ask").disabled)$("ask").click();
  },650);
}
function citeAnswer(text){
  return text.split(/(\[\d+\])/g).map(part=>{
    if(!/^\[\d+\]$/.test(part))return document.createTextNode(part);
    const a=el("a",part);a.href="#fonte-"+part.slice(1,-1);
    a.onclick=()=>{const more=$(a.hash.slice(1))?.closest("details");if(more)more.open=true;};
    return a;
  });
}
async function overview(question=""){
  const id=turn,box=$("answer"),input=$("moreQuery");
  if($("ask").disabled||!evidence)return;
  const requestId=++overviewId;
  if(!question){box.replaceChildren();studyHistory=[];discussion="";$("follow").hidden=true;}
  else box.append(el("strong",question));
  const reply=el("div","Lendo os trechos no seu computador…");
  box.append(reply);
  $("moreSend").disabled=input.disabled=true;
  $("ask").textContent="Reiniciar análise";
  try{
    const result=await streamOverview({...evidence,key:handoffKey,followup:question,context:discussion,style:$("studyStyle").value,depth:$("studyDepth").value},reply,id,requestId);
    if(id!==turn||requestId!==overviewId)return;
    reply.replaceChildren(...citeAnswer(result.answer));
    studyHistory.push([question||lastQuery,result.answer.slice(0,4200)]);
    const proof=el("details","","proof");
    proof.append(el("summary","Conferir trechos usados"));
    for(const src of result.proof||[]){
      proof.append(el("strong","["+src.n+"] "+src.título+" · "+(src.ocr?"OCR":src.full_page?"Página recuperada":"Excerto")),el("p",src.trecho));
    }
    box.append(el("p",(result.checks||[]).join(" "),"note"),proof);
    discussion=(discussion+"\n"+(question||lastQuery)+"\n"+result.answer).slice(-1100);
    $("aiInfo").textContent="Síntese local · Clique nas referências para conferir os trechos";
    $("follow").hidden=false;input.value="";
  }catch(e){if(id===turn&&requestId===overviewId)reply.textContent=e.message;}
  finally{if(id===turn&&requestId===overviewId){
    $("ask").disabled=$("moreSend").disabled=input.disabled=false;
    $("ask").textContent="Gerar novamente";
  }}
}
$("ask").onclick=()=>{overview();};
$("follow").onsubmit=e=>{
  e.preventDefault();
  const q=$("moreQuery").value.trim();
  if(q)overview(q);
};

$("monitor").onclick=async()=>{
  const id=show("Motores e cache");
  const info=el("p","","meta"),table=el("div","","stats");
  const clear=button("Limpar cache",async()=>{
    clear.disabled=true;
    try{
      await api("/limpar",{});
      if(id!==modalId)return;
      clear.textContent="Cache limpo";
      if(lastQuery){turn++;rows=[];alternatives=[];evidence=null;$("answer").replaceChildren();$("results").replaceChildren();$("sourceLinks").hidden=$("academic").hidden=$("pages").hidden=$("assistant").hidden=true;$("state").textContent="Cache limpo. Pesquise novamente."; $("refresh").disabled=false;}
      await update();
    }catch(e){info.textContent=e.message;}
  },"read");
  const categories={web:"Web",images:"Imagens",code:"Código",papers:"Artigos",books:"Livros",news:"Notícias"};
  const group=el("select"),diagnosis=el("p","","note"),tools=el("div","","actions diagnostic");
  group.setAttribute("aria-label","Categoria do teste");
  for(const [key,label] of Object.entries(categories))group.add(new Option(label,key));
  group.value=profile==="works"?"books":categories[profile]?profile:"web";
  let tests={};
  function explain(){
    diagnosis.textContent="Consulta de teste · “"+tests[group.value]+"”. Inclui as reservas disponíveis e respeita as pausas.";
  }
  group.onchange=explain;
  const test=button("Testar motores",async()=>{
    group.disabled=test.disabled=true;
    diagnosis.textContent="Consultando os motores de "+categories[group.value]+"…";
    try{
      const result=await api("/motores/testar",{profile:group.value});
      if(id!==modalId)return;
      const status=Object.values(result.observations);
      const hits=status.filter(x=>x==="Respondeu").length,empty=status.filter(x=>x==="Sem resultados").length;
      diagnosis.textContent=status.length?"Teste de "+categories[group.value]+" · "+hits+" com resultados · "+empty+" sem resultados · "+(status.length-hits-empty)+" com falha. Termo usado · “"+tests[group.value]+"”.":"Todos os motores desta categoria estão em pausa.";
      await update();
    }catch(e){diagnosis.textContent=e.message;}
    finally{group.disabled=test.disabled=false;}
  },"read");
  test.disabled=true;
  tools.append(group,test,clear);
  const times=el("p","","note");

  body.append(info,tools,diagnosis,times,el("p","O peso começa em 1,00× e varia entre 0,75× e 1,25× nas buscas do idioma selecionado. Testes manuais e cache não alteram o peso. A pausa indica quanto falta para o motor poder ser consultado de novo. Fora da seleção conta respostas sem candidatos aproveitados após os filtros e o limite da busca. O tempo é o do grupo.","note"),table);
  async function update(){
    clearTimeout(timer);
    try{
      const data=await api("/motores?language="+encodeURIComponent($("lang").value));
      times.textContent=Object.entries(data.phases||{}).map(([k,v])=>k.replaceAll("_"," ")+" · "+v.ultimo+" s (média "+v.media+" s, n="+v.n+")").join(" | ");
      if(id!==modalId)return;
      if(!Object.keys(tests).length){tests=data.tests;explain();test.disabled=false;}
      const queried=data.engines.filter(x=>x.calls).length;
      const ok=data.engines.filter(x=>x.last==="Respondeu").length;
      const active=data.engines.filter(x=>x.remaining&&x.enabled).length;
      info.textContent=ok+" com resultados · "+queried+" consultados de "+data.engines.length+" · "+active+" em pausa · "+data.engines.filter(x=>!x.enabled).length+" desativados · "+data.entries+(data.entries===1?" busca no cache":" buscas no cache");
      const t=el("table");const h=el("tr");
      for(const name of ["Motor","Última resposta","Com resultados","Vazias","Falhas","Fora da seleção","Peso","Tempo do grupo","Na Victorique"])h.append(el("th",name));
      t.append(h);
      for(const e of data.engines.sort((a,b)=>b.remaining-a.remaining||b.calls-a.calls)){
        const line=el("tr"),pause=e.remaining?" · pausa de "+(e.remaining<60?e.remaining+" s":Math.floor(e.remaining/60)+" min "+(e.remaining%60)+" s"):"";
        line.append(el("td",e.name),el("td",e.last+pause,e.remaining?"warn":e.last==="Respondeu"?"ok":""),el("td",e.calls?e.success+" / "+e.calls:"—"),el("td",e.empty),el("td",e.errors),el("td",e.filtered||0),el("td",Number(e.weight??1).toFixed(2).replace(".",",")+"×"),el("td",e.calls?e.duration+" s":"—")); 
        const control=el("td"),toggle=button(e.enabled?"Desativar":"Ativar",async()=>{
          toggle.disabled=true;
          try{
            await api("/motores/configurar",{name:e.name,enabled:!e.enabled});
            if(id!==modalId)return;
            diagnosis.textContent=e.name+(e.enabled?" desativado.":" ativado.")+" A mudança vale a partir da próxima busca.";
            await update();
          }catch(err){diagnosis.textContent=err.message;toggle.disabled=false;}
        },"read");
        toggle.setAttribute("aria-label",toggle.textContent+" "+e.name);
        if(!e.enabled)line.className="disabledEngine";
        control.append(toggle);line.append(control);t.append(line);
      }
      if(data.index?.records)info.textContent+=" · Índice local com "+data.index.records.toLocaleString("pt-BR")+" registros de "+data.index.sites+" sites, incluindo "+data.index.texts+" com texto ou resumo.";
      table.replaceChildren(t);
    }catch(e){info.textContent=e.message;}
    if(id===modalId)timer=setTimeout(update,10000);
  }
  await update();
};
const initial=new URLSearchParams(location.search).get("q")?.trim();
if(initial){history.replaceState(null,"","/");$("q").value=initial.slice(0,400);search();}

const vpnButton=$("vpn"),vpnLabel=$("vpnLabel");
let loadingVPN;
const level=load=>load<=75?"low":load<=90?"medium":"high";
function badge(v){
  if(v.status==="direct"){vpnButton.disabled=true;vpnLabel.textContent="Sem VPN";vpnButton.title="Conexão direta";vpnButton.setAttribute("aria-label","Conexão direta");return;}
  const connected=v.servers.find(x=>x.name===v.active);
  vpnButton.className=v.switching?"medium":connected?level(connected.load):v.status==="running"?"low":v.status==="inactive"?"":"high";
  vpnLabel.textContent=v.switching?"Conectando…":connected?v.active+" · "+connected.load+"%":v.active||"VPN";
  if(v.health?.recent.alert&&!v.switching){
    vpnLabel.textContent+=" · alerta";vpnButton.className="high";
  }
  vpnButton.title=v.active?"Servidor atual da Proton VPN":"Carga dos servidores da Proton VPN";
}
async function statusVPN(){
  if(!loadingVPN)loadingVPN=api("/vpn").then(v=>{badge(v);return v;}).finally(()=>loadingVPN=null);
  return loadingVPN;
}
function vpnRow(s){
  const row=el("div","","vpnRow "+level(s.load));
  const title=el("span",s.name);title.append(el("small",s.city));
  const meter=el("meter");meter.max=100;meter.value=s.load;meter.setAttribute("aria-label","Carga de "+s.name);
  row.append(title,meter,el("strong",s.load+"%"));return row;
}
vpnButton.onclick=async()=>{
  const id=show("Proton VPN","network");
  const head=el("div","","vpnTop"),controls=el("div","","vpnControls"),info=el("p","Consultando a Proton…","note");
  const caption=el("p","","note"),section=el("div","","vpnList");
  const choice=el("select");choice.setAttribute("aria-label","País do servidor");
  const heading=el("div","","actions"),title=el("strong","Servidores gratuitos");
  heading.append(title,choice);
  const health=el("div","","health");
  body.append(head,info,controls,health,heading,caption,section);
  let data,asking=false,until=0;
  function list(){
    const rows=data.servers.filter(x=>!choice.value||x.name.startsWith(choice.value+"-"));
    section.replaceChildren(...rows.map(vpnRow));
    title.textContent="Servidores gratuitos · "+rows.length;
    caption.textContent=!rows.length?"Carga indisponível. Se persistir, abra o app Proton VPN para atualizar a lista local.":"Menor carga primeiro · Até 75% baixa, 76–90% moderada, 91–100% alta. Medição de "+new Date(Date.now()-data.age*1000).toLocaleTimeString("pt-BR")+".";
  }
  choice.onchange=list;
  function actions(){
    if(asking)return;
    controls.replaceChildren();
    if(data.status==="inactive"||data.status==="unavailable"){
      controls.append(el("p",data.status==="inactive"?"A identificação do servidor atual e a troca precisam de ativação no Docker.":"O controle local não respondeu. Verifique o Gluetun.","note"));
      if(data.status==="inactive"){
        controls.append(el("code","Consulte LEIA-ME-IA.txt para configurar o controle local."));
      }
      return;
    }
    const wait=Math.max(0,Math.ceil((until-Date.now())/1000)),recover=data.pending||data.status==="stopped";
    const toggle=button(data.switching?"Reconectando…":recover?"Retomar VPN":wait?"Aguarde "+Math.floor(wait/60)+":"+String(wait%60).padStart(2,"0"):"Trocar servidor",()=>{
      asking=true;
      const submit=button(recover?"Retomar VPN":"Confirmar troca",async()=>{
        submit.disabled=true;cancel.disabled=true;clearTimeout(timer);
        try{await api("/vpn/trocar",{});info.textContent="Reconectando…";asking=false;await update();}
        catch(e){info.textContent=e.message;asking=false;actions();}
      },"read");
      const cancel=button("Cancelar",()=>{asking=false;actions();});
      controls.replaceChildren(el("p",recover?"Isso vai iniciar o túnel do Gluetun.":"As buscas e o LibreWolf que usam o proxy podem perder a conexão por alguns segundos. O Gluetun escolhe um servidor gratuito e pode repetir o atual. Há um intervalo local de dez minutos entre trocas.","note"),submit,cancel);
    },"read");
    toggle.disabled=data.switching||(!recover&&wait>0);
    controls.append(toggle);
  }
  async function update(){
    if(id!==modalId)return;
    try{
      data=await statusVPN();if(id!==modalId)return;
      until=Date.now()+data.cooldown*1000;
      const connected=data.servers.find(x=>x.name===data.active);
      head.replaceChildren(el("small","GLUETUN  /  WIREGUARD"),el("h2",data.switching?"Reconectando…":data.active||({inactive:"Carga da rede Proton",running:"Servidor ainda não identificado",stopped:"Túnel parado"}[data.status]||"Controle indisponível")));
      if(connected)head.append(el("strong",connected.city+" · "+connected.load+"% de carga",level(connected.load)));
      info.textContent=data.message||"O filtro abaixo serve para comparar os servidores. A seleção do Gluetun é automática.";
      const selected=choice.value;
      const names=new Intl.DisplayNames(["pt-BR"],{type:"region"});
      choice.replaceChildren(new Option("Todos os países",""),...Array.from(new Set(data.servers.map(s=>s.name.split("-")[0]))).sort().map(c=>new Option(names.of(c),c)));
      choice.value=selected;choice.hidden=!data.servers.length;
      drawHealth(health,data);list();actions();
    }catch(e){info.textContent="Não foi possível consultar a VPN.";}
    if(id===modalId)timer=setTimeout(update,data?.switching?2500:30000);
  }
  await update();
};
function updateVPNBadge(){
  if(!document.hidden&&!modal.open)statusVPN().catch(()=>{vpnLabel.textContent="VPN";vpnButton.className="";});
}
updateVPNBadge(); setInterval(updateVPNBadge,60000);
document.addEventListener("visibilitychange",updateVPNBadge);

// Citations from the local chat identify only local records. Never follow an arbitrary URL here.
window.addEventListener("DOMContentLoaded", async()=>{
  const params=new URLSearchParams(location.hash.slice(1));
  const section=params.get("obra"),entry=params.get("verbete");
  if(/^[a-f0-9]{24}$/.test(section||"")){
    const pos=Math.max(0,Number(params.get("pos"))||0);
    await openStudy({section,offset:pos});
    const prose=body.querySelector(".prose");
    if(prose&&pos>0){
      const walk=document.createTreeWalker(prose,NodeFilter.SHOW_TEXT);
      let node,at=pos;
      while((node=walk.nextNode())){
        if(at<node.length){
          const r=document.createRange();
          r.setStart(node,at);r.setEnd(node,at+1);
          const sc=prose.closest(".scrollText");
          sc.scrollTop+=r.getBoundingClientRect().top-sc.getBoundingClientRect().top-sc.clientHeight/3;
          break;
        }
        at-=node.length;
      }
    }
  }else if(/^[1-9]\d{0,7}$/.test(entry||"")){
    const id=show("Dicionário","studyReader");
    try{
      const item=await api("/dicionarios/"+entry);
      if(id===modalId)body.append(el("small",item.name),el("h2",item.title),el("div",item.body,"prose"),link("Fonte ↗",item.url));
    }catch(e){if(id===modalId)body.append(el("p",e.message));}
  }
});
