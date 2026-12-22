(() => {
  const esc=escapeHtml;
  async function render() {
    const id=state.bootstrap.user.id;
    const here=()=>state.page==="moderation" && state.bootstrap?.user.id===id;
    const data=await api("/api/moderation");
    if(!here()) return;
    const labels={internal_sampling:"Internal sampling",double_marking:"Double marking",checking:"Checking process"};
    $("app").innerHTML='<section class="page-heading"><div><h1>Post-assessment moderation</h1><p>Request independent sampling and record professional review decisions.</p></div></section>'+
      (data.choices.length?'<section class="report-panel"><h2>Request independent review</h2><form class="feedback-form" id="moderationRequest"><label>Feedback sample<select name="feedback_id">'+data.choices.map(x=>'<option value="'+x.id+'">'+esc(x.assignment+" · "+x.learner)+'</option>').join("")+'</select></label><label>Review type<select name="kind">'+Object.entries(labels).map(([k,v])=>'<option value="'+k+'">'+v+'</option>').join("")+'</select></label><label>Independent reviewer<select name="verifier_id" required></select></label><label>Sampling reason<textarea name="sampling_reason" minlength="5" required></textarea></label><label>Actual mark (optional)<input type="number" min="0" name="original_mark"></label><label>Maximum mark (optional)<input type="number" min="1" name="maximum_mark"></label><button class="button-primary">Request review</button></form></section>':"")+
      (data.reviews.length?data.reviews.map(r=>'<section class="report-panel" data-moderation-id="'+r.id+'"><h2>'+labels[r.kind]+'</h2><p>'+esc(r.author)+' · '+esc(r.verifier)+' · Feedback revision '+r.feedback_version+'</p><p>'+esc(r.feedback)+'</p><p>'+esc(r.sampling_reason)+'</p><p>'+esc(r.stale?"Feedback changed":r.decision||"Awaiting review")+'</p>'+
      (r.original_mark!==null?'<p>Recorded mark: '+r.original_mark+' / '+r.maximum_mark+'</p>':"")+
      (r.decision?'<p>'+esc(r.decision_note)+'</p>':"")+(r.can_review?'<form class="feedback-form" data-review-decision><label>Outcome<select name="decision"><option value="agreed">Agreed</option><option value="amendments_required">Amendments required</option></select></label><label>Review note<textarea name="note" required minlength="5"></textarea></label>'+(r.kind==="double_marking"&&r.maximum_mark!==null?'<label>Second mark (optional)<input type="number" name="second_mark" min="0" max="'+r.maximum_mark+'"></label>':"")+'<button class="button-primary">Record review</button></form>':"")+
      (r.decision&&!r.stale?'<button class="button-ghost" data-document="/api/documents/moderation/'+r.id+'/'+r.kind+'">Download review form</button> <button class="button-ghost" data-document="/api/documents/moderation/'+r.id+'/assessment_report">Download assessment report</button>':"")+'</section>').join(""):'<p>No moderation records yet.</p>');
    const form=$("moderationRequest");
    const run=async(button,callback)=>{button.disabled=true;try{await callback();if(here())await render();}catch(e){if(here())notify(e.message);}finally{button.disabled=false;}};
    const choice=()=>data.choices.find(x=>x.id===Number(form.elements.feedback_id.value));
    const options=()=>{form.elements.verifier_id.innerHTML=choice().candidates.map(c=>'<option value="'+esc(c.id)+'">'+esc(c.name)+'</option>').join("");form.querySelector("button").disabled=!choice().candidates.length;};
    if(form){options();form.elements.feedback_id.addEventListener("change",options);form.addEventListener("submit",e=>{e.preventDefault();const f=form.elements;run(form.querySelector("button"),()=>api("/api/moderation",{method:"POST",body:JSON.stringify({feedback_id:choice().id,expected_version:choice().version,kind:f.kind.value,verifier_id:f.verifier_id.value,sampling_reason:f.sampling_reason.value,original_mark:f.original_mark.value===""?null:Number(f.original_mark.value),maximum_mark:f.maximum_mark.value===""?null:Number(f.maximum_mark.value)})}));});}
    $("app").querySelectorAll("[data-review-decision]").forEach(form=>form.addEventListener("submit",e=>{e.preventDefault();const f=form.elements;run(form.querySelector("button"),()=>api("/api/moderation/"+form.closest("[data-moderation-id]").dataset.moderationId+"/decision",{method:"POST",body:JSON.stringify({decision:f.decision.value,note:f.note.value,second_mark:f.second_mark?.value?Number(f.second_mark.value):null})}));}));
  }
  window.moderation={render};
})();
