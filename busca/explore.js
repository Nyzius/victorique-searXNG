"use strict";
function goToTab(key,query){
  if(modal.open)modal.close();
  $("q").value=query;
  document.querySelector('[data-profile="'+key+'"]').click();
}
function connectionRequest(q,section=""){
  return api("/relacoes",{q,section,comments:$("connectBible").checked});
}
function translationButtons(v){
  const box=line(el("strong",v.label));
  const opts=[["ave","Ave-Maria"],["matos","Matos Soares (1956)"],["vulgata","Vulgata Clementina"],["neo","Nova Vulgata"]];
  const pair=["Primeira tradução","Segunda tradução"].map((name,i)=>{
    const menu=el("select");menu.setAttribute("aria-label",name);
    opts.forEach(([id,text])=>menu.append(new Option(text,id)));menu.selectedIndex=i;
    box.append(menu);return menu;
  });
  const msg=el("small"),result=el("div","","parallel");
  const compare=shortButton("Comparar",async()=>{
    compare.disabled=true;msg.textContent="Consultando Bíblia Católica Online…";result.replaceChildren();
    try{
      const data=await api("/paralelo",{q:v.label,left:pair[0].value,right:pair[1].value});
      for(const col of data.columns)result.append(link(col.name+" ↗",col.url));
      data.columns[0].lines.forEach((_,i)=>{
        for(const col of data.columns){
          const p=el("p");p.append(el("strong",String(data.start+i)+" "),document.createTextNode(col.lines[i]||"Sem correspondência numérica."));result.append(p);
        }
      });
      msg.textContent="Alinhamento pela numeração. Confira diferenças entre edições, especialmente nos Salmos.";
      if(data.columns.every(c=>c.lines.some(Boolean)))result.append(shortButton("Comparar com Qwen",()=>askQwen(data.columns.map(c=>({title:c.name+" · "+v.label,text:c.lines.filter(Boolean).join(" ")})))));
    }catch(e){msg.textContent=e.message;}
    finally{compare.disabled=false;}
  });
  box.append(compare,msg,result);
  return box;
}
function graphPanel(data,back=null){
  const root=el("section","","relationTree"),branches=el("div","","branches");
  const center=el("div","","relationFocus");
  center.append(el("small","Grafo local"),el("h2",data.focus));
  if(back)center.append(shortButton("Voltar à passagem",()=>openStudy(back)));
  root.append(center,branches);
  function branch(title,children){
    if(!children.length)return;
    const block=el("section","","branch");
    block.append(el("strong",title),...children);branches.append(block);
  }
  branch("Autores, obras e conceitos",data.entities.filter(Boolean).map(x=>shortButton(x,()=>showGraph(x))));
  branch("Referências no texto",data.references.map(x=>shortButton(x,()=>showGraph(x))));
  const groups=new Map();
  for(const n of data.nodes){
    const label=n.relation;
    if(!groups.has(label))groups.set(label,[]);
    groups.get(label).push(n);
  }
  for(const [kind,nodes] of groups){
    const children=nodes.map(n=>{
      const box=el("div","","connection");
      const open=button(n.title,()=>openStudy(n));
      box.append(el("small",[n.target,n.author,n.book].filter(Boolean).join(" · ")),line(open,shortButton("Explorar →",()=>showGraph("",n))));
      return box;
    });
    if(children.length>4){
      const rest=el("details");rest.append(el("summary","Mais "+(children.length-4)+" conexões"),...children.splice(4));
      children.push(rest);
    }
    branch(kind,children);
  }
  if(!branches.children.length)branches.append(el("p","Nenhum vínculo explícito encontrado no índice local."));
  return root;
}
async function showGraph(q,doc=null){
  const id=show("Conexões do acervo","relations");
  body.append(el("p","Lendo o grafo local…"));
  try{
    const data=await connectionRequest(q,doc?.section||"");
    if(id!==modalId)return;
    body.replaceChildren(...data.verses.map(translationButtons),graphPanel(data,doc));
  }catch(e){if(id===modalId)body.textContent=e.message;}
}
async function relatedBar(id,q){
  const data=await connectionRequest(q);
  if(id!==turn)return;
  const items=data.entities.map(x=>shortButton(x,()=>showGraph(x)));
  items.push(shortButton("Grafo de relações",()=>showGraph(q)));
  $("connections").replaceChildren(line(...items),...data.verses.map(translationButtons));
  $("connections").hidden=false;
}
function compactHit(key,r){
  if(key==="dictionary"||key==="definitions")return dictionaryCard(r);
  if(key==="videos")return videoCard(r);
  const box=el("article","","quickHit");
  if(key==="images"){
    const a=link("",r.url),img=el("img");
    img.src=r.preview;img.loading="lazy";img.alt=r.title;a.append(img);box.append(a);
  }
  const info=el("div");
  const title=r.section?button(r.title,()=>openStudy(r)):link(r.title+" ↗",r.url);
  info.append(el("small",[r.relation,r.source||r.engine,r.author].filter(Boolean).join(" · ")),el("h3"));
  info.lastChild.append(title);
  if(r.snippet)info.append(el("p",r.snippet.slice(0,240)));
  box.append(info);return box;
}
async function unified(id,q,refresh){
  const offline=$("onlyLocal").checked;
  const tabs=[["works","Obras"],["dictionary","Dicionário"],["definitions","Dentro das definições"]];
  if(!offline)tabs.push(["web","Web"],["papers","Artigos"],["books","Livros"],["news","Notícias"],["videos","Vídeos"],["images","Imagens"],["code","Código"]);
  let finished=0,failed=0;
  const update=()=>{if(id===turn)$("state").textContent=finished+" de "+tabs.length+" grupos consultados"+(failed?" · "+failed+(failed===1?" indisponível":" indisponíveis"):"")+(offline?" · Só acervo local":" · Busca externa");};
  update();
  const jobs=tabs.map(([key,title])=>{
    const group=el("section","","resultGroup"),hits=el("div"),dest=key==="definitions"?"dictionary":key;
    const more=shortButton("Ver mais →",()=>{
      if(dest==="dictionary"){$("definitionMode").checked=key==="definitions";dictionaries.value="";}
      goToTab(dest,q);
    });
    group.append(line(el("h2",title),more),hits);hits.append(el("small","Pesquisando…"));
    $("results").append(group);
    return async()=>{
      try{
        const opts={local_only:offline,profile:dest,q,language:$("lang").value,refresh,comments:$("connectBible").checked,definitions:key==="definitions"};
        if(key==="works")opts.advanced={view:"global",translate:true};
        const data=await api("/buscar",opts);
        if(id!==turn)return;
        const list=data.rows.slice(0,key==="images"?4:3);
        hits.replaceChildren(...list.map(r=>compactHit(key,r)));
        if(!list.length){
          const down=data.warning||Object.values(data.observations||{}).some(x=>!["Respondeu","Sem resultados"].includes(x));
          hits.append(el("small",data.warning||(down?"Não houve resposta útil das fontes.":"Nenhuma correspondência.")));
          if(down)failed++;
        }
      }catch(e){failed++;hits.textContent=e.message;}
      finally{finished++;update();}
    };
  });
  // Bound simultaneous requests to avoid crowding out the active tab.
  async function next(){while(jobs.length&&id===turn)await jobs.shift()();}
  await Promise.all([next(),next(),next(),next()]);
}
