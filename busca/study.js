"use strict";
const shortButton=(label,fn)=>button(label,fn,"read");
const fmt=n=>(n||0).toLocaleString("pt-BR");
const when=t=>new Date(t*1000).toLocaleString("pt-BR",{dateStyle:"short",timeStyle:"short"});
function field(label,value="",type="input"){
  const node=el(type);
  node.placeholder=label;node.value=value;node.setAttribute("aria-label",label);
  return node;
}
function line(...nodes){
  const bar=el("div","","studyBar");
  bar.append(...nodes);return bar;
}
function drawHealth(node,v){
  const r=v.health?.recent;
  node.replaceChildren();
  if(!r)return;
  const load=v.servers.find(x=>x.name===v.active)?.load;
  const msg=!v.active?"Sem identificação do servidor.":r.n<8||r.engines<3?"Coletando amostras de motores.":
    r.alert?(r.blocked>r.slow?"Bloqueios em vários motores. Aguarde as pausas antes de testar novamente.":
    "Vários motores falharam. Confira o túnel e considere testar outro servidor."):
    load>90?"Carga alta. Confira o desempenho antes de trocar.":"Sem falha generalizada nas amostras recentes.";
  node.append(el("strong",msg,r.alert?"warn":""),el("p","Hora atual e duas anteriores · "+r.replies+" de "+r.n+" chamadas respondidas · "+r.slow+" expiradas · "+r.blocked+" bloqueadas.","note"));
  if(v.health.recurring?.length)node.append(el("p","Falhas recorrentes neste servidor e em outros nos últimos 14 dias · "+v.health.recurring.join(", ")+". Trocar de servidor pode ter pouco efeito nesses motores.","warn"));
  const list=el("details");
  list.append(el("summary","Desempenho por servidor · últimos 14 dias"));
  for(const s of v.health.stats){
    list.append(el("p",s.server+" · "+Math.round(s.rate)+"% responderam · "+s.hits+" com resultados · "+s.empty+" vazias · "+s.n+" chamadas em "+s.engines+" motores"+(s.n<8||s.engines<3?" · amostra pequena":""),"note"));
  }
  list.append(el("small","Inclui testes manuais. Os motores consultados podem variar. Uma falha também pode ocorrer no site de destino. Não guardamos as consultas nessas métricas."));
  node.append(list);
}

$("libraries").onclick=()=>{
  const id=show("Bibliotecas","libraries");
  const summary=el("p","Lendo o índice local…","note"),cards=el("div","","libGrid");
  body.append(line(shortButton("Fichas, edições e duplicatas",()=>catalogCards())),summary,pacePanel(),cards,el("p","Cada entrada pode ser uma página de catálogo, um capítulo ou uma obra. O total muda conforme novas entradas aparecem. As falhas incluem revisões de entradas já verificadas.","note"));
  async function update(){
    try{
      const [data,extra,gpu]=await Promise.all([api("/bibliotecas"),api("/acervo/estado"),api("/prioridade").catch(()=>null)]);
      if(id!==modalId)return;
      const sum=k=>fmt(data.reduce((s,x)=>s+x[k],0));
      summary.textContent=sum("sections")+" seções locais · "+sum("done")+" de "+sum("total")+" entradas verificadas · "+extra.status+" · "+fmt(Object.values(extra.counts).reduce((a,b)=>a+b,0))+" / "+sum("fragments")+" vetores · última cópia "+(extra.backup?when(extra.backup):"pendente");
      if(gpu)summary.textContent+=" · GPU · "+(gpu.reason||(gpu.background?"Vetorizando":"Disponível"))+(gpu.gpu?" · "+gpu.gpu[1]+"% de uso · "+gpu.gpu[0]+" MiB livres":"");
      cards.replaceChildren(...data.map(x=>{
        const box=el("div","","studyCard"),bar=el("progress"),paused=x.pausa>Date.now()/1000;
        bar.max=x.total||1;bar.value=x.done;bar.setAttribute("aria-label",x.nome);
        const percent=x.total?Math.floor(x.done*100/x.total)+"%":"—";
        box.append(line(el("strong",x.nome),el("span",percent)),bar,
          el("small",fmt(x.done)+" / "+fmt(x.total)+" verificadas · "+fmt(x.errors)+" falhas",x.errors?"warn":""),
          el("small",fmt(x.books)+" obras · "+fmt(x.sections)+" seções locais"),
          el("small",!x.ativa?"Desativada":paused?"Pausa até "+when(x.pausa):x.estado||"Aguardando"),
          el("small",x.calls+" chamadas na última hora"+(x.limite?" · teto de "+x.limite:"")));
        if(x.ocr)box.append(el("small","Extração de PDF e OCR · "+x.ocr));
        const info=el("small",fmt(extra.counts[x.id])+" / "+fmt(x.fragments)+" vetores");
        async function changeLibrary(action,limit){
          try{
            await api("/acervo/gerenciar",{site:x.id,action,limit});
            if(id===modalId){clearTimeout(timer);await update();}
          }catch(e){info.textContent=e.message;}
        }
        box.append(info,line(shortButton(x.ativa?"Pausar":"Retomar",()=>changeLibrary(x.ativa?"pause":"resume")),
          shortButton("Limite por hora",()=>{
            const max=x.id==="fc"?720:500;
            const value=prompt("Teto de chamadas por hora, de 1 a "+max,x.limite);
            if(value===null)return;
            if(!/^[0-9]+$/.test(value)||+value<1||+value>max){info.textContent="Use um inteiro entre 1 e "+max+".";return;}
            changeLibrary("limit",+value);
          })));
        return box;
      }));
    }catch(e){summary.textContent=e.message;}
    if(id===modalId)timer=setTimeout(update,15000);
  }
  update();
};

function popup(title){
  const dialog=el("dialog","","popup"),content=el("div","","popupContent");
  dialog.append(line(el("strong",title),shortButton("Fechar",()=>dialog.close())),content);
  document.body.append(dialog);dialog.onclose=()=>dialog.remove();dialog.showModal();
  return {dialog,content};
}
function reference(x){
  return [...new Set([x.author,x.book,x.title,x.ref,x.bibliography,x.source,x.url].filter(Boolean))].join(" · ");
}
function record(x){
  return {title:(x.title||x.book||x.url||"Passagem").slice(0,1000),section:x.section||"",
    url:x.url||"",ref:reference(x).slice(0,2400)};
}
const alter=(action,id=0,value="",folder="")=>api("/estudo/alterar",{action,id,value,folder});
function editor(title,desc,value,save,opts=null){
  const {dialog,content}=popup(title),error=el("small","","warn");
  const input=field(opts?"Nome da coleção":"Anotação opcional",value,opts?"input":"textarea");
  input.maxLength=opts?80:3000;
  content.append(el("p",desc,"note"),input);
  if(opts){
    const list=el("datalist");list.id="colecoes";
    input.setAttribute("list",list.id);
    for(const name of new Set(opts))list.append(new Option(name,name));
    content.append(list);
  }
  const done=shortButton("Salvar",async()=>{
    done.disabled=true;
    try{await save(input.value.trim());dialog.close();}
    catch(e){error.textContent=e.message;done.disabled=false;}
  });
  input.onkeydown=e=>{if(e.key==="Enter"&&(opts||e.ctrlKey)){e.preventDefault();done.click();}};
  content.append(line(done,error));input.focus();input.select();
}
const folders=data=>data.items.filter(x=>x.kind==="favorite").map(x=>x.folder);
function star(row){
  const b=shortButton("☆ Salvar",async()=>{
    try{
      const data=await api("/estudo");
      editor("Salvar em coleção",row.title,"Favoritos",async folder=>{
        await api("/estudo/item",{...record(row),kind:"favorite",folder});
        b.textContent="★ Salvo";
      },folders(data));
    }catch(e){b.textContent=e.message;}
  });
  return b;
}

$("saved").onclick=()=>{
  const id=show("Meu estudo","shelf");
  const tabs=line(),list=el("div"),options=line(),filter=field("Filtrar por título, referência ou anotação");
  const status=el("p","","note");
  body.append(tabs,options,filter,status,list);
  let kind="favorite",folder="",data;
  async function reload(operation){
    try{
      if(operation)await operation;
      data=await api("/estudo");if(id===modalId)draw();
    }catch(e){status.textContent=e.message;}
  }
  function draw(){
    tabs.replaceChildren();options.replaceChildren();list.replaceChildren();
    for(const [key,label] of [["favorite","Coleções"],["note","Marcações"],["history","Histórico"]]){
      const b=button(label,()=>{kind=key;filter.value="";draw();});
      b.setAttribute("aria-pressed",kind===key);tabs.append(b);
    }
    const names=[...new Set(folders(data))].sort();
    if(!names.includes(folder))folder="";
    if(kind==="favorite"){
      const select=el("select");select.setAttribute("aria-label","Coleção");
      select.append(new Option("Todas as coleções",""),...names.map(n=>new Option(n,n)));
      select.value=folder;select.onchange=()=>{folder=select.value;draw();};options.append(select);
      if(folder)options.append(shortButton("Renomear",()=>editor("Renomear coleção","Usar um nome existente une as coleções.",folder,async name=>{
        await alter("rename",0,name,folder);folder=name;await reload();
      },names)));
    }else if(kind==="history"){
      const toggle=el("input"),label=el("label");toggle.type="checkbox";toggle.checked=data.history;
      toggle.onchange=()=>reload(alter(toggle.checked?"enable":"disable"));
      label.append(toggle," Guardar as últimas 200 leituras neste computador");
      options.append(label,shortButton("Limpar histórico",()=>{if(confirm("Apagar todo o histórico de leitura?"))reload(alter("clear"));}));
    }
    const query=filter.value.toLowerCase().trim();
    const items=data.items.filter(x=>x.kind===kind&&(kind!=="favorite"||!folder||x.folder===folder)&&
      [x.ref,x.title,x.note,x.quote,x.folder].join(" ").toLowerCase().includes(query));
    status.textContent=items.length?items.length+" registros":"Nada para mostrar.";
    for(const x of items){
      const card=el("article"),tools=line();
      card.append(el("strong",x.title),el("small",(x.folder?x.folder+" · ":"")+when(x.stamp)),el("small",x.ref));
      if(x.quote)card.append(el("blockquote",x.quote));
      if(x.note)card.append(el("p",x.note));
      if(x.url.startsWith("https://www.youtube.com/watch?v="))tools.append(link("Assistir ↗",x.url));
      else if(x.section||x.url.startsWith("https://"))tools.append(shortButton("Ler",()=>openStudy(x)));
      if(x.url)tools.append(link("Original ↗",x.url));
      if(kind==="favorite")tools.append(shortButton("Mover",()=>editor("Mover para coleção",x.title,x.folder,async name=>{
        await alter("move",x.id,name);await reload();
      },names)));
      if(kind==="note")tools.append(shortButton("Editar",()=>editor("Editar anotação",x.quote,x.note,async note=>{
        await alter("edit",x.id,note);await reload();
      })),shortButton("Copiar com referência",e=>copyQuote(x.quote,x.ref,e.currentTarget)));
      tools.append(shortButton("Remover",()=>{
        if(kind!=="note"||confirm("Excluir a marcação e sua anotação?"))reload(alter("delete",x.id));
      }));
      card.append(tools);list.append(card);
    }
  }
  filter.oninput=()=>{if(data)draw();};reload();
};

async function copyQuote(text,ref,b){
  const value="“"+text.trim()+"”\n— "+ref;
  const label=b.textContent;
  try{
    await navigator.clipboard.writeText(value);
    b.textContent="Copiado";setTimeout(()=>b.textContent=label,1700);
  }catch{
    const {content}=popup("Copie com Ctrl+C");
    const area=field("Passagem e referência",value,"textarea");
    content.append(area);area.focus();area.select();
  }
}

// Limit local inference to the selected text, or a window around relevant terms.
function excerpt(text,question,cap){
  if(text.length<=cap)return text;
  const terms=new Set(question.toLowerCase().match(/[\p{L}\p{N}]{4,}/gu)||[]);
  let score=-1,best=0;
  for(let i=0;i<text.length;i+=Math.floor(cap/2)){
    const part=text.slice(i,i+cap).toLowerCase();
    const n=[...terms].filter(t=>part.includes(t)).length;
    if(n>score){score=n;best=i;}
  }
  return text.slice(best,best+cap);
}
function askQwen(sources,search=""){
  const {content}=popup("Conversar com a Victorique");
  const input=field("Pergunte sobre os trechos…","","textarea"),chat=el("div","","conversation");
  const evidenceBox=el("details"),sample=el("div");
  input.maxLength=600;
  evidenceBox.append(el("summary","Conferir trechos enviados"),sample);
  let previous="";
  if(search)chat.append(el("small","Pesquisa · "+search));
  function build(){
    const cap=Math.floor(4600/sources.length);
    return sources.map((x,i)=>{
      const title=(x.title||"Fonte "+(i+1)).slice(0,260);
      return title+"\n"+excerpt(x.text,input.value,cap-title.length-1);
    });
  }
  const preview=()=>sample.replaceChildren(...build().map((t,i)=>el("p","["+(i+1)+"] "+t,"note")));
  input.oninput=preview;preview();
  const send=shortButton("Enviar ao Qwen",async()=>{
    const question=input.value.trim();if(!question)return input.focus();
    const excerpts=build();
    input.disabled=send.disabled=true;
    const answer=el("p","Analisando localmente…");
    chat.append(el("strong",question),answer);chat.scrollTop=chat.scrollHeight;
    try{
      const out=await api("/estudo/perguntar",{question,previous,excerpts,search,style:$("studyStyle").value});
      answer.textContent=out.answer;
      previous=(question+"\n"+out.answer).slice(0,750);
      const citations=el("details");citations.append(el("summary","Fontes desta resposta"));
      excerpts.forEach((text,i)=>citations.append(el("p","["+(i+1)+"] "+text,"note")));
      chat.append(el("p",(out.checks||[]).join(" "),"note"),citations);input.value="";preview();
    }catch(e){answer.textContent=e.message;}
    finally{input.disabled=send.disabled=false;input.focus();chat.scrollTop=chat.scrollHeight;}
  });
  input.onkeydown=e=>{if(e.ctrlKey&&e.key==="Enter")send.click();};
  const presets=line();
  for(const label of ["Explicar a tese","Resumir os argumentos",sources.length>1?"Comparar as fontes":"Examinar objeções"]){
    presets.append(shortButton(label,()=>{input.value=label+" com base nos trechos.";preview();input.focus();}));
  }
  content.append(el("small","Análise de "+sources.length+" trechos, limitada a 4.600 caracteres de fontes. Confira as citações. A conversa termina ao fechar."),evidenceBox,chat,presets,input,send);
  input.focus();
}
function picked(){
  return [...document.querySelectorAll(".forQwen:checked")].map(n=>rows[+n.value]);
}
function updateConsult(){
  const n=picked().length;
  $("consult").textContent=n?"Perguntar ao Qwen · "+n+"/6":"Perguntar ao Qwen";
}
$("consult").onclick=async()=>{
  const current=turn,selected=picked(),sources=(selected.length?selected:rows).filter(x=>!x.external_bible&&x.snippet?.trim()&&x.snippet!==x.title).slice(0,6);
  if(!sources.length){$("state").textContent="Não há trechos disponíveis para analisar.";return;}
  const b=$("consult");b.disabled=true;
  try{
    const evidence=await Promise.all(sources.map(async x=>{
      if(!x.section||x.passage)return {title:[x.author,x.book,x.ref,x.title].filter(Boolean).join(" · "),text:x.snippet};
      const doc=await api("/obras/"+x.section);
      const start=Math.max(0,(x.offset||0)-Math.floor(900/sources.length));
      return {title:[doc.ref,doc.author,doc.book,doc.title,x.bibliography].filter(Boolean).join(" · "),text:doc.body.slice(start,start+4400)};
    }));
    if(current===turn)askQwen(evidence,lastQuery);
  }catch(e){$("state").textContent=e.message;}
  finally{b.disabled=false;}
};

let pinned=null;
function pin(doc){
  pinned=doc;
  const bar=$("pinned");bar.hidden=!doc;bar.replaceChildren();
  if(doc){
    bar.append(line(el("span","Comparar com “"+doc.title+"” · Abra outro texto."),shortButton("Cancelar",()=>pin(null))));
    modal.close();
  }
}
function pick(doc){
  return {title:reference(doc),text:doc.choice?.text||doc.text};
}
async function loadDocument(row){
  if(row.section){
    const r=await api("/obras/"+row.section);
    return {...r,section:row.section,showOther:row.showOther,text:r.body,marks:row.marks,offset:row.offset,target:row.quote?row:null};
  }
  const key=row.reader||(await api("/estudo/reabrir/"+row.id)).reader;
  const r=await api("/ler",{key});
  return {...r,url:row.url,text:r.content,target:row.quote?row:null};
}
function notesFor(row){
  return api("/estudo/marcacoes",{section:row.section||"",url:row.section?"":row.url});
}
async function openStudy(row){
  const id=show(row.section?"Leitura do acervo":"Leitura","studyReader");
  body.append(el("p",row.section?"Abrindo a edição local…":"Carregando o texto…"));
  try{
    const [r,data,left]=await Promise.all([loadDocument(row),notesFor(row),pinned?notesFor(pinned):null]);
    if(id!==modalId)return;
    const docs=pinned?[pinned,r]:[r];pin(null);
    const grid=el("div","","readingGrid"+(docs.length>1?" dual":""));
    const tools=line(shortButton(docs.length>1?"Comparar com Qwen":"Perguntar ao Qwen",()=>askQwen(docs.map(pick))),
      el("small","Selecione texto para marcar, copiar ou analisar."));
    if(row.parentVolume)tools.append(shortButton("← Sumário do livro",()=>volumeContents(row.parentVolume,row.editionIndex,row.section)));
    body.replaceChildren(tools,grid);
    if(docs.length>1)tools.append(shortButton("Encerrar comparação",()=>{
      docs.shift();grid.firstChild.remove();grid.classList.remove("dual");
      tools.lastChild.remove();tools.firstChild.textContent="Perguntar ao Qwen";
    }));
    for(const doc of docs){
      const pane=el("div","","readingPane");grid.append(pane);
      reader(pane,doc,doc===r?data:left,id);
    }
  }catch(e){
    if(id!==modalId)return;
    body.replaceChildren(el("p",e.message));
    if(row.url)body.append(link("Abrir original ↗",row.url));
  }
}

// The Vatican edition has stable paragraph numbers and several levels of headings.
function cicContents(entries,list,filter,open,focus,matches=new Map(),info){
  const fold=t=>t.toLowerCase().normalize("NFD").replace(/\p{M}/gu,"");
  const labels=new Map(entries.map(e=>[e.id,fold([...e.path,e.preview].join(" "))]));
  filter.placeholder="Ir ao § ou filtrar por assunto e início do texto";
  filter.setAttribute("aria-label",filter.placeholder);
  list.classList.add("cicIndex");
  function row(e){
    const b=button("",()=>open(e));
    b.append(el("strong","§ "+e.seq),el("span",e.preview+(e.preview.length>=96?"…":"")));
    if(matches.has(e.id))b.classList.add("foundChapter");
    if(e.id===focus)b.setAttribute("aria-current","true");
    return b;
  }
  function branch(parent,items,level,expand){
    for(let i=0;i<items.length;){
      const e=items[i],label=e.path[level];
      if(!label){parent.append(row(e));i++;continue;}
      let end=i+1;
      while(end<items.length&&items[end].path[level]===label)end++;
      const group=items.slice(i,end),last=group.at(-1);
      const d=el("details"),s=el("summary",label);
      s.append(el("small",e===last?"§ "+e.seq:"§§ "+e.seq+"–"+last.seq));
      d.append(s);parent.append(d);
      const fill=()=>{if(d.open&&d.childElementCount===1)branch(d,group,level+1,expand);};
      d.ontoggle=fill;
      if(expand||group.some(x=>x.id===focus)){d.open=true;fill();}
      i=end;
    }
  }
  return function render(onlyHits=false){
    const q=fold(filter.value.trim()),num=q.match(/^(?:cic\s*)?§?\s*(\d{1,4})$/);
    const filtered=entries.filter(e=>(!onlyHits||matches.has(e.id))&&
      (num?e.seq===Number(num[1]):labels.get(e.id).includes(q)));
    list.replaceChildren();
    if(info)info.textContent=fmt(filtered.length)+" de "+fmt(entries.length)+" parágrafos";
    if(!filtered.length)list.append(el("p","Nenhum parágrafo encontrado."));
    else branch(list,filtered,0,filtered.length<=40);
    const extras=entries.filter(e=>e.extra);
    if(!onlyHits&&extras.length&&(!q||"outras notas".includes(q))){
      const box=el("details","","cicExtras");
      const total=extras.reduce((n,e)=>n+e.extra[2],0);
      box.append(el("summary","Outras notas · "+total));
      box.append(el("small","Notas sem chamada segura na edição do Vaticano, agrupadas pelo intervalo de parágrafos da fonte."));
      for(const e of extras){
        const [first,last,count]=e.extra;
        box.append(button("§§ "+first+"–"+last+" · "+count+(count===1?" nota":" notas"),()=>open(e,true)));
      }
      box.open=!!q;list.append(box);
      if(q&&!filtered.length)list.replaceChildren(box);
    }
    list.scrollTop=0;
    const current=list.querySelector("[aria-current]");
    if(current&&!q)list.scrollTop=current.getBoundingClientRect().top-list.getBoundingClientRect().top-list.clientHeight/3;
  };
}

function cicReading(scroll,text,cic){
  const targets=new Map();
  function notes(group,title){
    const rows=Object.entries(group||{});
    if(!rows.length)return;
    const box=el("details","","cicNotes");
    if(group===cic.other)box.classList.add("cicOther");
    box.append(el("summary",title+" · "+rows.length));
    for(const [number,content] of rows){
      const p=el("p");
      p.append(el("strong","("+number+") "),content);
      box.append(p);
      if(group===cic.notes)targets.set(number,{box,p});
    }
    scroll.append(box);
  }
  for(const paragraph of cic.intro)scroll.append(el("blockquote",paragraph));
  scroll.append(text);
  if(cic.table){
    const box=el("details","","cicNotes"),table=el("table");
    box.append(el("summary",cic.table.title),table);
    cic.table.rows.forEach((cells,i)=>{
      const tr=el("tr");table.append(tr);
      for(const cell of cells)tr.append(el(i?"td":"th",cell));
    });
    scroll.append(box);
  }
  notes(cic.notes,"Notas de rodapé");
  notes(cic.other,"Outras notas da seção sem chamada identificada");
  return targets;
}

function reader(pane,doc,data,id){
  const nav=line(),tools=line(),text=el("div","","prose"),status=el("small","","status");
  const scroll=el("div","","scrollText"),find=field("Buscar neste texto"),counter=el("small");
  const notes=el("details","","readerNotes"),index=el("details","","toc");
  const prev=shortButton("← Anterior",()=>go(doc.prev)),next=shortButton("Próxima →",()=>go(doc.next));
  const search=line(find,shortButton("↑",()=>jump(-1)),counter,shortButton("↓",()=>jump(1)));
  let hits=[],pos=-1,annotations=[],busy=false;
  const footnotes=doc.cic?cicReading(scroll,text,doc.cic):null;
  function center(mark){
    if(mark)scroll.scrollTop+=mark.getBoundingClientRect().top-scroll.getBoundingClientRect().top-scroll.clientHeight/3;
  }
  function jump(delta){
    if(!hits.length)return;
    hits[pos]?.classList.remove("current");
    pos=(pos+delta+hits.length)%hits.length;
    hits[pos].classList.add("current");center(hits[pos]);
    counter.textContent=(pos+1)+" / "+hits.length;
  }
  function locate(n){
    if(doc.text.slice(n.start,n.start+n.quote.length)===n.quote)return n.start;
    const p=doc.text.indexOf(n.quote);
    return p===doc.text.lastIndexOf(n.quote)?p:-1;
  }
  function paint(focus=false){
    const needle=find.value.trim(),words=new Set(doc.marks||[]),ranges=[],points=new Set([0,doc.text.length]);
    const add=(a,b,cls,key)=>{
      points.add(a);points.add(b);ranges.push({a,b,cls,key});
    };
    const calls=new Map();
    if(footnotes?.size){
      for(const m of doc.text.matchAll(/\(\s*(\d{1,3})\s*\)/gu)){
        if(!footnotes.has(m[1])||calls.has(m[1]))continue;
        calls.set(m[1],m.index);
        points.add(m.index);points.add(m.index+m[0].length);
      }
    }
    for(const n of annotations){
      const a=locate(n);if(a>=0)add(a,a+n.quote.length,"annotation",n.id);
    }
    if(needle){
      const regex=new RegExp(needle.replace(/[.*+?^$()|[\]\\]/g,"\\$&"),"giu");
      for(const m of doc.text.matchAll(regex))add(m.index,m.index+m[0].length,"hit");
    }else if(words.size){
      for(const m of doc.text.matchAll(/[\p{L}\p{N}]+/gu)){
        if(words.has(m[0].toLowerCase().normalize("NFD").replace(/\p{M}/gu,"")))add(m.index,m.index+m[0].length,"hit");
      }
    }
    const ordered=[...points].sort((a,b)=>a-b);
    ranges.sort((a,b)=>a.a-b.a);let active=[],j=0,best=Infinity;
    const fragment=document.createDocumentFragment();
    hits=[];pos=-1;
    for(let i=0;i<ordered.length-1;i++){
      const a=ordered[i],value=doc.text.slice(a,ordered[i+1]);
      active=active.filter(t=>t.b>a);
      while(j<ranges.length&&ranges[j].a<=a)active.push(ranges[j++]);
      const num=value.match(/^\(\s*(\d{1,3})\s*\)$/)?.[1];
      if(num&&calls.get(num)===a){
        const target=footnotes.get(num);
        const call=button(value,()=>{
          target.box.open=true;
          target.p.tabIndex=-1;target.p.focus({preventScroll:true});center(target.p);
          target.p.onkeydown=e=>{
            if(e.key==="Escape"){e.preventDefault();call.focus({preventScroll:true});center(call);}
          };
        },"cicCall");
        call.title="Nota "+num+" · "+target.p.textContent;
        call.setAttribute("aria-label","Ler nota "+num);
        fragment.append(call);
        if(active.length===0)continue;
        // Preserve annotation and search highlights on a selected call.
        call.replaceChildren();
      }
      if(!active.length){fragment.append(value);continue;}
      const mark=el("mark",value,active.map(t=>t.cls).join(" "));
      for(const t of active){
        if(t.key)mark.classList.add("n"+t.key);
        if(t.cls==="hit"&&a===t.a){
          const d=Math.abs(a-(needle?0:doc.offset||0));
          if(d<best){best=d;pos=hits.length;}
          hits.push(mark);
        }
      }
      if(num&&calls.get(num)===a)fragment.lastChild.append(mark);
      else fragment.append(mark);
    }
    text.replaceChildren(fragment);
    counter.textContent=hits.length?fmt(hits.length):needle?"0":"";
    if(focus&&hits.length)jump(0);
  }
  let delay;
  find.type="search";find.maxLength=300;
  find.oninput=()=>{clearTimeout(delay);delay=setTimeout(()=>paint(true),140);};
  find.onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();jump(e.shiftKey?-1:1);}};
  function capture(){
    const s=window.getSelection();
    if(!s.rangeCount||s.isCollapsed||!text.contains(s.anchorNode)||!text.contains(s.focusNode))return;
    const range=s.getRangeAt(0),before=document.createRange();
    before.selectNodeContents(text);before.setEnd(range.startContainer,range.startOffset);
    doc.choice={start:before.toString().length,text:range.toString()};
    status.textContent=fmt(doc.choice.text.length)+" caracteres selecionados";
  }
  text.onmouseup=text.onkeyup=capture;
  text.ontouchend=()=>setTimeout(capture,100);
  text.onmousedown=()=>{doc.choice=null;status.textContent="";};
  function annotate(){
    capture();const selected=doc.choice;
    if(!selected?.text.trim())return status.textContent="Selecione uma passagem no texto.";
    if(selected.text.length>4000)return status.textContent="Selecione até 4.000 caracteres.";
    const item={...record(doc),kind:"note",start:selected.start,quote:selected.text};
    editor("Marcar passagem",item.quote,"",async note=>{
      const result=await api("/estudo/item",{...item,note});
      data.items.unshift({...item,id:result.id,note});
      doc.choice=null;refreshNotes();paint();status.textContent="Marcação salva em Meu estudo.";
    });
  }
  function reveal(n){
    const mark=text.querySelector(".n"+n.id);
    if(!mark){status.textContent="O trecho mudou. A cópia está em Meu estudo.";return;}
    notes.open=false;center(mark);mark.classList.add("current");setTimeout(()=>mark.classList.remove("current"),1800);
  }
  function refreshNotes(){
    annotations=data.items.filter(x=>x.kind==="note"&&(doc.section?x.section===doc.section:x.url===doc.url));
    notes.replaceChildren(el("summary","Marcações · "+annotations.length));notes.hidden=!annotations.length;
    for(const n of annotations){
      const b=button((n.note||n.quote).slice(0,160),()=>reveal(n));
      b.title=n.quote;notes.append(b);
    }
  }
  async function go(section,showOther=false){
    if(!section||busy)return;
    busy=true;status.textContent="Abrindo…";
    try{
      const [loaded,fresh]=await Promise.all([loadDocument({section,showOther}),notesFor({section})]);
      if(id!==modalId||!pane.isConnected)return;
      docsReplace(doc,loaded);reader(pane,doc,fresh,id);
    }catch(e){status.textContent=e.message;busy=false;}
  }
  function docsReplace(old,next){
    for(const k of Object.keys(old))delete old[k];
    Object.assign(old,next);
  }
  if(doc.section){
    prev.disabled=!doc.prev;next.disabled=!doc.next;
    nav.append(prev,next);
    index.append(el("summary","Sumário"));
    index.ontoggle=async()=>{
      if(!index.open||index.children.length>1)return;
      const key=doc.section,filter=field("Filtrar sumário"),list=el("div","","tocList");
      index.append(filter,list);
      try{
        const chapters=await api("/sumario/"+key);
        if(key!==doc.section)return;
        index.firstChild.textContent="Sumário · "+fmt(chapters.length);
        if(chapters[0]?.path){
          const render=cicContents(chapters,list,filter,(e,other)=>go(e.id,other),key);
          filter.oninput=()=>render();render();return;
        }
        function populate(){
          const q=filter.value.trim().toLowerCase();
          list.replaceChildren(...chapters.filter(r=>(r.title+" "+r.ref).toLowerCase().includes(q)).map(r=>{
            const b=button([r.ref,r.title].filter(Boolean).join(" · "),()=>go(r.id));
            if(r.id===key)b.setAttribute("aria-current","true");return b;
          }));
          const current=list.querySelector("[aria-current]");
          if(current)list.scrollTop=current.offsetTop-list.offsetTop;
        }
        filter.oninput=populate;populate();
      }catch(e){list.textContent=e.message;}
    };
  }else index.hidden=true;
  if(doc.section)nav.append(shortButton("Conexões",()=>showGraph("",doc)));
  if(doc.url)nav.append(link("Fonte ↗",doc.url));
  nav.append(star(doc),shortButton("Comparar",()=>pin(doc)));
  tools.append(shortButton("Marcar e anotar",annotate),shortButton("Copiar com referência",e=>{
    capture();copyQuote(doc.choice?.text||doc.text,reference(doc),e.currentTarget);
  }),shortButton("Limpar seleção",()=>{doc.choice=null;status.textContent="";window.getSelection().removeAllRanges();}));
  const heading=el("div","","readerTitle");
  heading.append(el("small",[doc.author,doc.book,doc.source,doc.ref].filter(Boolean).join(" · ")),el("h2",doc.title));
  if(doc.divisions?.length)heading.append(el("small",doc.divisions.join(" › ")));
  for(const ref of doc.references||[]) heading.append(shortButton(ref.label,()=>openStudy(ref)));
  if(doc.cic){
    const context=doc.cic.path.slice(0,-1).join(" › ");
    if(context)heading.firstChild.textContent=context;
    prev.textContent="← § "+(doc.seq-1);next.textContent="§ "+(doc.seq+1)+" →";
    prev.hidden=!doc.prev;next.hidden=!doc.next;
  }else scroll.append(text);
  scroll.tabIndex=0;
  if(doc.license)scroll.append(el("small",doc.license));
  if(doc.truncated)scroll.append(el("small","Prévia limitada a 200 mil caracteres. Continue na fonte."));
  if(doc.card)nav.append(shortButton("Ficha",()=>catalogCards(doc.card)));
  pane.replaceChildren(heading,nav,index,search,tools,status,notes,scroll);
  refreshNotes();paint(true);
  if(doc.showOther){
    const other=scroll.querySelector(".cicOther");
    if(other){other.open=true;center(other);}
  }
  if(doc.target)reveal(doc.target);
  if(doc.choice)status.textContent=fmt(doc.choice.text.length)+" caracteres selecionados";
  if(data.history)api("/estudo/item",{kind:"history",...record(doc)}).catch(e=>status.textContent=e.message);
}

let selectedFamily="";
function advancedFilters(){
  return {view:workMode,translate:$("translateWorks").checked,sites:[...$("scopeList").querySelectorAll("input:checked")].map(n=>n.value),
    mode:$("matchMode").value,role:$("partRole").value,phrase:$("phrase").value.trim(),
    exclude:$("exclude").value.trim(),title:$("inTitle").value.trim(),metadata:$("metadata").value.trim(),family:selectedFamily};
}
function hasAdvanced(){
  const f=advancedFilters();
  return f.sites.length||f.role||f.phrase||f.exclude||f.title||f.metadata||f.family;
}
function refreshScope(){
  const group=$("scopeList"),selected=advancedFilters().sites;
  const sources=new Map(collection.map(r=>[r.site,r.source]));
  group.replaceChildren();
  for(const [site,name] of sources){
    const label=el("label"),b=el("input");b.type="checkbox";b.value=site;b.checked=selected.includes(site);
    b.onchange=()=>{
      for(const k of ["workSite","workAuthor","workBook"])$(k).value="";
      adjustFilters();
    };
    label.append(b," "+name);group.append(label);
  }
  $("scopeNote").textContent=selectedFamily?"Grupo de edições · "+selectedFamily:selected.length?selected.length+" bibliotecas selecionadas":"Sem restrição adicional";
  return selected;
}
$("translateWorks").onchange=()=>{if(profile==="works"&&currentText())search();};
$("resetAdvanced").onclick=()=>{
  $("translateWorks").checked=true;
  selectedFamily="";
  for(const k of [...filterIds,"phrase","exclude","metadata","inTitle","partRole"])$(k).value="";
  $("matchMode").value="all";$("scopeList").replaceChildren();adjustFilters();
};

async function catalogCards(key=""){
  const {dialog,content}=popup("Fichas bibliográficas");
  const status=el("p","Carregando fichas…","note"),filter=field("Título, autor, ISBN, editora ou ano");
  const mode=el("select"),list=el("div");
  mode.setAttribute("aria-label","Agrupar fichas");
  mode.append(new Option("Todas as obras","all"),new Option("Edições relacionadas","related"),new Option("Texto idêntico","same"));
  content.append(status,line(filter,mode),list);
  const fields={author:"Autor",isbn:"ISBN",editora:"Editora",ano:"Ano",tradutor:"Tradutor",edicao:"Edição",corrente:"Corrente filosófica",grupo:"Grupo comum de edições e traduções"};
  let cards=[];
  function edit(c){
    const pop=popup("Editar ficha"),inputs={};
    pop.content.append(el("p",c.book+" · "+c.site,"note"));
    for(const [k,title] of Object.entries(fields)){
      const input=field(title,k==="grupo"?c.family:c[k]||"");input.maxLength=300;
      pop.content.append(el("small",title),input);inputs[k]=input;
    }
    const err=el("small","","warn");
    const save=async reset=>{
      const values=reset?{}:Object.fromEntries(Object.entries(inputs).map(([k,x])=>[k,x.value.trim()]));
      if(!c.grupo&&values.grupo===c.family)delete values.grupo;
      try{
        await api("/acervo/ficha",{k:c.k,values});
        pop.dialog.close();await load();if(profile==="works")await loadWorks(true);
      }catch(e){err.textContent=e.message;}
    };
    pop.content.append(line(shortButton("Salvar",()=>save(false)),shortButton("Restaurar dados automáticos",()=>save(true))),err);
  }
  function draw(){
    const counts=new Map(),families=new Map();
    for(const c of cards){
      counts.set(c.digest,1+(counts.get(c.digest)||0));
      families.set(c.family,1+(families.get(c.family)||0));
    }
    const current=cards.find(c=>c.k===key);
    const query=filter.value.toLowerCase().trim();
    const selected=cards.filter(c=>(!current||current.family===c.family||current.digest===c.digest)
        &&(mode.value==="all"||(mode.value==="related"?families.get(c.family)>1:counts.get(c.digest)>1))
        &&[c.book,c.family,c.site,...Object.keys(fields).map(k=>c[k])].join(" ").toLowerCase().includes(query))
        .sort((a,b)=>a.family.localeCompare(b.family,"pt-BR"));
    status.textContent=fmt(selected.length)+" fichas · "+fmt(cards.length-counts.size)+" cópias textuais no acervo. Dados automáticos podem ser corrigidos. Para associar traduções, use o mesmo grupo nas fichas.";
    list.replaceChildren();
    let i=0;
    function more(){
      for(const c of selected.slice(i,i+30)){
        const card=el("article");
        card.append(el("strong",c.book),el("p",[c.author,c.site,c.lang].filter(Boolean).join(" · ")),
          el("small",Object.keys(fields).filter(k=>c[k]&&k!=="author"&&k!=="grupo").map(k=>fields[k]+" "+c[k]).join(" · ")),
          el("p",c.family+" · "+families.get(c.family)+" no grupo"+(counts.get(c.digest)>1?" · texto repetido":""),"note"));
        card.append(line(shortButton("Editar",()=>edit(c)),shortButton("Pesquisar grupo",async()=>{
          dialog.close();if(modal.open)modal.close();
          $("q").value="";$("resetAdvanced").click();selectedFamily=c.family;
          $("advanced").open=true;document.querySelector('[data-profile="works"]').click();
          await loadWorks();refreshScope();$("q").focus();search();
        })));
        list.append(card);
      }
      i+=30;
      if(i<selected.length)list.append(shortButton("Mostrar mais",e=>{e.currentTarget.remove();more();}));
    }
    more();
  }
  async function load(){
    try{cards=await api("/acervo/fichas");draw();}
    catch(e){status.textContent=e.message;}
  }
  filter.oninput=mode.onchange=draw;await load();
}

function volumeResult(row){
  const card=el("article","","volumeResult"),title=el("h2"),ed=row.editions[0];
  const open=()=>volumeContents(row);
  const meta=line(el("span",row.source+" · "+(editionNames[row.language]||row.language||"Acervo local")));
  meta.classList.add("meta");
  meta.append(shortButton("Ver sumário",open));
  title.append(button(row.title,open,"chapter"));
  const counts=[fmt(ed.n)+(ed.n===1?" seção":" seções")];
  if(row.editions.length>1)counts.push(row.editions.length+" edições");
  if(row.hits.length)counts.push(row.hits.length+(row.hits.length===1?" trecho encontrado":" trechos encontrados"));
  card.append(meta,title,el("p",row.author),el("small",counts.join(" · ")));
  return card;
}

async function volumeContents(row,editionIndex=0,focus=""){
  const id=show("Sumário","volumeDialog");
  const ed=row.editions[editionIndex],heading=el("h2",row.title),controls=line();
  const filter=field("Filtrar por capítulo, página ou referência"),list=el("div","","chapterList");
  const info=el("small","Carregando seções…"),matches=new Map(row.hits.map(r=>[r.section,r]));
  if(row.editions.length>1){
    const choices=el("select");choices.setAttribute("aria-label","Escolher edição");
    row.editions.forEach((e,i)=>choices.append(new Option(e.source+" · "+fmt(e.n)+" seções",i)));
    choices.value=editionIndex;choices.onchange=()=>volumeContents(row,+choices.value);controls.append(choices);
  }
  if(ed.card)controls.append(shortButton("Ficha e edições",()=>catalogCards(ed.card)));
  controls.append(shortButton("Pesquisar nesta obra",async()=>{
    await loadWorks();
    if(id!==modalId)return;
    $("resetAdvanced").click();
    $("workSite").value=ed.site;$("edition").value=ed.lang;adjustFilters();
    $("workAuthor").value=row.author;adjustFilters();
    $("workBook").value=row.title==="Suma Teológica"?row.title:ed.book;adjustFilters();
    if(!$("workBook").value){info.textContent="Edição indisponível. Atualize a busca.";return;}
    modal.close();$("q").value="";$("q").focus();$("q").scrollIntoView({block:"center"});
    $("results").replaceChildren();$("assistant").hidden=$("pages").hidden=$("tools").hidden=true;
    $("q").placeholder="Pesquisar em "+$("workBook").value;
  }));
  body.append(heading,el("small",[row.author,ed.source,editionNames[ed.lang]||ed.lang].filter(Boolean).join(" · ")),controls,filter,info,list);
  try{
    const entries=await api("/sumario/"+ed.first);
    if(id!==modalId)return;
    let hitsOnly=false;
    const hits=entries.filter(e=>matches.has(e.id));
    if(hits.length){
      const toggle=shortButton("Só trechos encontrados · "+hits.length,()=>{
        hitsOnly=!hitsOnly;toggle.setAttribute("aria-pressed",hitsOnly);populate();
      });
      controls.append(toggle);
    }
    const renderCic=entries[0]?.path?cicContents(entries,list,filter,
      (e,showOther)=>openStudy({...matches.get(e.id),section:e.id,showOther,parentVolume:row,editionIndex}),focus,matches,info):null;
    const normalize=t=>t.toLowerCase().normalize("NFD").replace(/\p{M}/gu,"");
    const ordered=entries.map(e=>({...e,label:[e.ref,e.title].filter(Boolean).join(" · ")}));
    function populate(){
      if(renderCic)return renderCic(hitsOnly);
      const query=normalize(filter.value.trim());
      const results=ordered.filter(e=>(!hitsOnly||matches.has(e.id))&&normalize(e.label).includes(query));
      info.textContent=fmt(results.length)+" de "+fmt(entries.length)+" seções disponíveis";
      list.replaceChildren(...results.map(e=>{
        const b=button(e.label,()=>openStudy({...matches.get(e.id),section:e.id,parentVolume:row,editionIndex}));
        if(matches.has(e.id))b.className="foundChapter";
        if(focus===e.id)b.setAttribute("aria-current","true");
        return b;
      }));
      list.scrollTop=0;
    }
    filter.oninput=populate;populate();
    if(focus)list.querySelector('[aria-current]')?.scrollIntoView({block:"center"});
  }catch(e){info.textContent=e.message;}
}
function pacePanel(){
  const box=el("details","","studyCard"),contents=el("div");
  box.append(el("summary","Dicionários · velocidade e prioridades"),contents);
  box.ontoggle=async()=>{
    if(!box.open)return;
    contents.textContent="Carregando…";
    try{draw(await api("/ritmo"));}catch(e){contents.textContent=e.message;}
  };
  function draw(rows){
    contents.replaceChildren(el("p","O teto é compartilhado por domínio. Os pesos dividem as vagas entre filas ativas. Verbetes exatos pesquisados na aba Dicionário passam à frente.","note"));
    function number(name,n,max){
      const input=field(name,n);
      input.type="number";input.min=1;input.max=max;input.required=true;input.style.width="6em";
      return input;
    }
    for(const r of rows){
      const card=el("div","","studyCard"),note=el("small");
      const cap=number("Teto por hora",r.ceiling,r.maximum);
      const weights=r.weights.map((n,i)=>number(r.names[i],n,100));
      card.append(el("strong",r.group==="lirio"?"Lírio Católico":r.names[0]),
        el("small",r.calls+" chamadas na última hora · ritmo configurado "+r.rate+"/h"+(r.pause>Date.now()/1000?" · pausa até "+when(r.pause):"")),
        line(el("span","Teto por hora (até "+r.maximum+")"),cap));
      if(weights.length>1)weights.forEach((w,i)=>card.append(line(el("span","Peso · "+r.names[i]),w)));
      const save=shortButton("Aplicar",async()=>{
        if(![cap,...weights].every(x=>x.reportValidity()))return;
        save.disabled=true;
        try{
          const updated=await api("/ritmo",{group:r.group,ceiling:+cap.value,weights:weights.map(x=>+x.value)});
          const row=updated.find(x=>x.group===r.group);
          note.textContent="Salvo · teto "+row.ceiling+"/h · ritmo "+row.rate+"/h";
        }catch(e){note.textContent=e.message;}
        finally{save.disabled=false;}
      });
      card.append(line(save,note));contents.append(card);
    }
  }
  return box;
}
