"use strict";
window.ResearchChat=(()=>{
  const by=id=>document.getElementById(id);
  const make=(tag,text)=>{const el=document.createElement(tag);el.textContent=text||"";return el;};
  const bar=by("researchBar"),mode=by("researchMode"),panel=by("researchPanel"),archive=by("researchArchive");
  const sites=by("researchSites"),author=by("researchAuthor"),book=by("researchBook"),dict=by("researchDictionary");
  const labels={auto:"Seleciona as fontes pelo assunto. A busca externa automática segue sua preferência de web.",
    chat:"Sem pesquisa ou ferramentas nesta rodada.",works:"Passagens locais. A comparação bíblica externa é opcional.",
    dictionary:"Definições e equivalentes dos índices locais. A consulta externa é opcional.",deep:"Combina dicionário, obras, artigos, livros e web."};
  let settings={},catalog=null;
  const local=by("researchLocal");
  try{local.checked=localStorage.getItem("researchLocal")==="1";}catch{}
  local.onchange=()=>{try{localStorage.setItem("researchLocal",local.checked?"1":"0");}catch{}update();};
  by("researchImport").onclick=async()=>{
    const btn=by("researchImport");btn.disabled=true;
    try{
      const result=await api("/api/research/import",{method:"POST",body:{}});
      await loadConversations();await switchConversation(result.id);
      toast("Pesquisa recebida");
    }catch(e){toast(e.message,"error");}finally{btn.disabled=false;}
  };
  const values=node=>Array.from(node.selectedOptions,o=>o.value);
  const put=(node,items,selected,placeholder)=>{
    node.replaceChildren();
    if(placeholder)node.append(new Option(placeholder,""));
    for(const [id,name] of items)node.append(new Option(name,id,false,selected.includes(id)));
  };
  function filters(){
    if(!catalog)return;
    const selected=values(sites);
    const all=catalog.works.filter(x=>!selected.length||selected.includes(x.site));
    const options=(rows,key)=>[...new Set(rows.map(x=>x[key]).filter(Boolean))].sort((a,b)=>a.localeCompare(b,"pt")).map(t=>[t,t]);
    put(author,options(all,"author"),[author.value],"Todos os autores");
    put(book,options(all.filter(x=>!author.value||x.author===author.value),"book"),[book.value],"Todas as obras");
  }
  function loadForm(){
    by("researchParallel").value=settings.parallel||"";
    by("researchComments").checked=settings.comments!==false;
    by("researchDefinitions").checked=!!settings.definitions;
    by("researchRemote").checked=!!settings.remote_dictionary;
    by("researchMemory").checked=!!settings.memory;
    by("researchVerify").checked=settings.verify!==false;
    by("researchSemantic").checked=settings.semantic!==false;
    by("researchPriority").checked=settings.priority!==false;
    by("researchNotebook").checked=!!settings.notebook;
    by("researchLens").value=settings.perspective||"balanced";
    by("researchStyle").value=settings.style||"natural";
    by("researchDepth").value=settings.depth||"normal";
    if(!catalog)return;
    put(sites,[...new Map(catalog.works.map(x=>[x.site,x.source]))],settings.sites||[]);
    author.value="";book.value="";filters();
    author.value=settings.author||"";filters();book.value=settings.book||"";
    put(dict,catalog.dictionaries.map(x=>[x.id,x.name]),[settings.dictionary],"Todos os dicionários locais");
  }
  function update(){
    for(const opt of mode.options)opt.disabled=local.checked&&!["auto","deep","chat","works","dictionary"].includes(opt.value);
    if(mode.selectedOptions[0]?.disabled)mode.value="auto";
    by("researchRemote").disabled=by("researchParallel").disabled=local.checked;
    const count=(settings.sites||[]).length+Number(!!settings.author)+Number(!!settings.book)+Number(!!settings.dictionary);
    by("researchConfig").textContent="Filtros"+(count?" · "+count:"")+(settings.memory?" · Memória":"");
    by("researchHint").textContent=local.checked?"Somente fontes e modelo locais. As opções externas estão suspensas.":labels[mode.value]||"Este modo pesquisa externamente.";
    mode.title=by("researchHint").textContent;
    const external=(settings.parallel&&["works","auto"].includes(mode.value))||settings.remote_dictionary&&["auto","dictionary"].includes(mode.value);
    by("researchNet").hidden=local.checked||!external&&!!labels[mode.value]&&mode.value!=="deep";
  }
  function reset(saved){
    settings={...saved};delete settings.action;delete settings.reference_text;
    if(saved?.local_only)local.checked=true;
    mode.value=settings.mode||"auto";
    update();
  }
  mode.onchange=update;
  sites.onchange=author.onchange=filters;
  by("researchConfig").onclick=async()=>{
    panel.showModal();loadForm();
    by("researchStatus").textContent="Carregando o catálogo…";
    by("researchApply").disabled=true;
    try{
      catalog=await api("/api/research/catalog");
      if(!panel.open)return;
      loadForm();by("researchStatus").textContent="Sem seleção inclui todas as bibliotecas. Use Ctrl para selecionar várias.";
    }catch(e){by("researchStatus").textContent=e.message;}
    finally{by("researchApply").disabled=false;}
  };
  by("researchClear").onclick=()=>{
    by("researchLens").value="balanced";sites.selectedIndex=-1;author.value="";book.value="";dict.value="";filters();
  };
  by("researchApply").onclick=()=>{
    if(!local.checked&&catalog&&dict.value==="faria"&&!by("researchRemote").checked){
      by("researchStatus").textContent="Esta fonte exige a opção de consulta. Selecione outra ou ative os verbetes externos.";
      by("researchRemote").focus();return;
    }
    if(catalog)Object.assign(settings,{sites:values(sites),author:author.value,book:book.value,dictionary:dict.value});
    Object.assign(settings,{perspective:by("researchLens").value,priority:by("researchPriority").checked,notebook:by("researchNotebook").checked,style:by("researchStyle").value,depth:by("researchDepth").value});
    Object.assign(settings,{parallel:by("researchParallel").value,comments:by("researchComments").checked,definitions:by("researchDefinitions").checked,remote_dictionary:by("researchRemote").checked,memory:by("researchMemory").checked,verify:by("researchVerify").checked,semantic:by("researchSemantic").checked});
    update();panel.close();
  };
  by("researchCancel").onclick=()=>panel.close();
  by("coveragePanel").ontoggle=async e=>{
    if(!e.target.open)return;
    const list=by("coverageList");
    list.textContent="Consultando os índices…";
    try{
      const data=await api("/api/research/coverage");
      list.replaceChildren(make("small","Fragmentos com vetores Nomic · atualização a cada minuto"));
      for(const row of data){
        const line=make("div");line.className="vCoverage";
        const ready=row.indexed!=null && row.total>0;
        line.append(make("span",row.name),make("span",ready?(100*row.indexed/row.total).toFixed(1)+"%":row.total===0?"Vazia":"Indisponível"));
        if(ready){
          const meter=make("progress");meter.max=row.total;meter.value=row.indexed;
          meter.setAttribute("aria-label",row.name);
          line.append(meter,make("small",row.indexed.toLocaleString("pt-BR")+" / "+row.total.toLocaleString("pt-BR")));
        }
        list.append(line);
      }
    }catch{list.textContent="Não foi possível abrir os índices agora.";}
  };
  function link(s,label){
    let u;
    const target=s.pdf&&/^[a-f0-9]{24}$/.test(s.section)
      ? "http://127.0.0.1:8889/original/"+s.section+"#page="+(Number(s.page)||1) : s.url;
    try{u=new URL(target);}catch{return make("span",label);}
    if(u.protocol!=="https:"&&u.origin!=="http://127.0.0.1:8889")return make("span",label);
    const a=make("a",label);a.href=u.href;a.rel="noopener noreferrer";a.target="_blank";a.title=s.title;return a;
  }
  function decorate(bubble,sources){
    if(!bubble||!sources?.some(s=>s.number))return;
    const walk=document.createTreeWalker(bubble,NodeFilter.SHOW_TEXT);
    const nodes=[];let n;
    while((n=walk.nextNode()))if(!n.parentElement.closest("a,pre,code,button"))nodes.push(n);
    for(const node of nodes){
      const frag=document.createDocumentFragment();
      let at=0;
      for(const m of node.data.matchAll(/\[(\d+)\]/g)){
        const s=sources.find(x=>x.number===+m[1]);
        if(!s)continue;
        const a=link(s,m[0]);a.className="researchRef";
        frag.append(node.data.slice(at,m.index),a);at=m.index+m[0].length;
      }
      if(at){frag.append(node.data.slice(at));node.replaceWith(frag);}
    }
  }
  function present(container,sources){
    container.researchSources=sources;
    const list=sources.filter(s=>s.number);
    if(!list.length)return;
    const details=make("details");details.className="researchProof";
    if(list[0].checks?.some(c=>c.includes("Citação literal não localizada"))){
      details.open=true;
      const warning=make("strong","Confira as fontes abaixo. Há citação que não coincide com o texto consultado.");
      warning.setAttribute("role","alert");
      container.append(warning);
    }
    details.append(make("summary","Fontes consultadas · "+list.length));
    const trace=make("details");trace.className="researchProof";
    trace.append(make("summary","Como as fontes foram escolhidas"));
    for(const step of list[0].steps||[]) trace.append(make("p",step));
    if(list[0].steps?.length)details.append(trace);
    if(list[0].discarded?.length){
      const rejected=make("details");
      rejected.append(make("summary","Passagens descartadas · "+list[0].discarded.length));
      for(const [name,why] of list[0].discarded)rejected.append(make("p",name+" — "+why));
      details.append(rejected);
    }
    for(const s of list){
      const row=make("div");
      if(s.indexOrigin)row.append(link({url:"http://127.0.0.1:8889/#obra="+s.indexOrigin},s.indexLabel),make("br"));
      row.append(link(s,"["+s.number+"] "+s.title));
      if(s.pdf&&s.section)row.append(link({...s,pdf:false}," · Texto indexado"));
      if(s.ocr||s.full_page)row.append(make("small",s.ocr?" · OCR":" · Página recuperada"));
      if(s.metadata_only)row.append(make("small","Apenas título e endereço."));
      if(s.consensus>1)row.append(make("small"," · "+s.consensus+" motores"));
      const card=s.evidenceCard;
      if(card){
        const fields=[card.authority,...(card.concepts||[]),...(card.roles||[]),...(s.divisions||card.divisions||[])];
        if(card.caution)fields.push("Conferir a transcrição");
        if(s.vectorCoverage)fields.push("Vetores desta seção "+s.vectorCoverage);
        row.append(make("p",fields.filter(Boolean).join(" · ")));
        for(const ref of s.internalReferences||[])row.append(link({...s,section:ref.section,pdf:false,url:"http://127.0.0.1:8889/#obra="+ref.section+"&pos="+ref.offset},ref.label));
      }
      if(s.excerpt)row.append(make("p",s.excerpt));
      details.append(row);
    }
    const refs=make("div");refs.className="researchQuick";
    for(const s of list){
      const name=(s.bible?s.source:s.ref)||s.source||s.title;
      refs.append(link(s,"["+s.number+"] "+(name.length>35?name.slice(0,34)+"…":name)));
    }
    container.append(refs,details);
    if(list[0].formal){
      const cert=make("details");cert.className="researchProof";
      cert.append(make("summary","Conferência lógica"),make("p",list[0].formal));
      container.append(cert);
    }
    const perf=list[0].performance;
    if(perf){
      const box=make("details");box.className="researchProof";
      box.append(make("summary","Desempenho · "+Math.floor(perf.elapsed/60)+" min "+Math.floor(perf.elapsed%60)+" s"));
      const table=make("table");table.className="vCost";
      const head=make("tr");
      for(const x of ["Etapa","Chamadas","Entrada","Saída","Tempo"])head.append(make("th",x));
      table.append(head);
      for(const [name,[n,a,b,t,estimated]] of Object.entries(perf.phases)){
        const tr=make("tr");
        for(const x of [name,n,(estimated?"≈ ":"")+a.toLocaleString("pt-BR"),b.toLocaleString("pt-BR"),t.toFixed(1)+" s"])tr.append(make("td",String(x)));
        table.append(tr);
      }
      box.append(table);
      if(perf.gpu.layers)box.append(make("p","Última carga llama.cpp · "+perf.gpu.layers+" camadas na GPU"));
      for(const [name,first,speed,estimate] of perf.speeds||[])box.append(make("small",name+" · primeiro token em "+first+" s · "+(estimate?"≈ ":"")+speed+" tokens/s"));
      if(perf.loops)box.append(make("p","Repetições interrompidas · "+perf.loops));
      for(const [label,n] of Object.entries(perf.cache))box.append(make("p",label+" · "+n+" reutilizações"));
      container.append(box);
    }
    if(list[0].operations?.length){
      const ops=make("details");ops.className="researchProof";
      ops.append(make("summary","Operações da Arte · "+list[0].operations.length));
      ops.append(make("small","A validade formal depende das premissas. Confira os textos citados."));
      for(const line of list[0].operations)ops.append(make("p",line));
      container.append(ops);
    }
    if(list[0].method?.length){
      const panel=make("details");panel.className="researchProof";
      panel.append(make("summary","Métodos filosóficos selecionados"));
      for(const line of list[0].method)panel.append(make("p",line));
      container.append(panel);
    }
    if(list[0].checks)container.append(make("small",list[0].checks.join(" ")));
  }
  by("researchCards").onclick=async()=>{
    const list=by("researchEntries");list.replaceChildren();by("researchCopy").disabled=true;
    try{
      const cards=await api("/api/research/notebook"),filter=make("input"),found=make("div");
      filter.placeholder="Filtrar assunto, categoria, obra ou nota";list.append(filter,found);
      filter.oninput=()=>{
        found.replaceChildren();
        for(const s of cards){
          if(![s.title,s.category,s.subject,s.note,...(s.evidenceCard?.concepts||[]),...(s.evidenceCard?.mentions||[])].join(" ").toLowerCase().includes(filter.value.toLowerCase()))continue;
          const row=make("article"),open=make("button","Abrir conversa");
          open.onclick=async()=>{archive.close();await switchConversation(s.conversation_id);};
          row.append(make("strong",[s.category,s.subject].filter(Boolean).join(" · ")),make("p",s.note),link(s,s.title),open);found.append(row);
        }
        if(!found.childNodes.length)found.textContent="Nenhuma ficha. Escolha uma categoria ao anotar uma referência na bibliografia.";
      };filter.oninput();
    }catch(e){list.textContent=e.message;}
  };
  by("researchLibrary").onclick=async()=>{
    const conv=currentConversationId,list=by("researchEntries");
    archive.showModal();list.replaceChildren();by("researchCopy").disabled=true;
    if(!conv){list.textContent="A bibliografia aparecerá após a primeira pesquisa.";return;}
    try{
      const path="/api/conversations/"+conv+"/bibliography",rows=await api(path);
      if(currentConversationId!==conv||!archive.open)return;
      if(!rows.length)list.textContent="Nenhuma fonte pesquisada nesta conversa.";
      by("researchCopy").disabled=!rows.length;
      by("researchCopy").onclick=async()=>{
        const text=rows.map((s,i)=>"["+(i+1)+"] "+s.title+" — "+(s.original||s.url)).join("\n");
        try{await navigator.clipboard.writeText(text);toast("Bibliografia copiada");}
        catch{const field=make("textarea");field.value=text;list.prepend(field);field.select();}
      };
      for(const s of rows.sort((a,b)=>Number(!!b.favorite)-Number(!!a.favorite))){
        const row=make("article"),notes=make("details"),favorite=make("input"),label=make("label"),note=make("textarea"),save=make("button","Salvar");
        favorite.type="checkbox";favorite.checked=!!s.favorite;label.append(favorite," Favorita");
        note.placeholder="Anotação pessoal";note.maxLength=2000;note.value=s.note||"";
        const category=make("select"),subject=make("input");subject.placeholder="Assunto";subject.maxLength=150;subject.value=s.subject||"";
        category.add(new Option("Fora do caderno",""));
        for(const name of ["Conceito","Tese","Objeção","Resposta","Citação","Questão aberta","Comentário","Posição aprovada","Revisão de posição","Relação entre autores","Obra consultada","Preferência intelectual"])category.add(new Option(name,name));
        category.value=s.category||"";
        notes.append(make("summary",s.favorite?"★ Favorita e anotações":s.note?"Ver anotação":"Favoritar ou anotar"),label,category,subject,note,save);
        save.onclick=async()=>{
          try{
            await api(path+"/"+s.message_id,{method:"POST",body:{number:s.number,category:category.value,subject:subject.value,note:note.value,favorite:favorite.checked}});
            notes.firstChild.textContent=favorite.checked?"★ Favorita e anotações":note.value?"Ver anotação":"Favoritar ou anotar";
            notes.open=false;toast("Referência atualizada");
          }catch(e){toast(e.message,"error");}
        };
        row.append(link(s,s.title));
        const card=s.evidenceCard;
      if(card){
        const fields=[card.authority,...(card.concepts||[]),...(card.roles||[]),...(s.divisions||card.divisions||[])];
        if(card.caution)fields.push("Conferir a transcrição");
        if(s.vectorCoverage)fields.push("Vetores desta seção "+s.vectorCoverage);
        row.append(make("p",fields.filter(Boolean).join(" · ")));
        for(const ref of s.internalReferences||[])row.append(link({...s,section:ref.section,pdf:false,url:"http://127.0.0.1:8889/#obra="+ref.section+"&pos="+ref.offset},ref.label));
      }
      if(s.excerpt)row.append(make("p",s.excerpt));
        row.append(notes);list.append(row);
      }
    }catch(e){list.textContent=e.message;}
  };
  by("researchClose").onclick=()=>archive.close();
  reset();
  return {reset,present,decorate,backend:cloud=>bar.hidden=cloud,
    options:()=>bar.hidden?null:{...settings,mode:mode.value,local_only:local.checked,...(local.checked?{parallel:"",remote_dictionary:false,dictionary:settings.dictionary==="faria"?"":settings.dictionary}:{})}};
})();
