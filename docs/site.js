'use strict';
const pick=selector=>document.querySelector(selector);
const screens={
  cast:['Desktop · 28:39','Who just walked out?',
    'In this scene, Michelle Yeoh and Hunter Schafer are still on screen. David Dencik is under “Just seen” for 30 seconds after his last appearance.',
    'Scene matches need a scan of the exact cut you’re watching. The full cast is available while you wait.',
    'A desktop view of the characters on screen, a recently seen actor and the episode cast.'],
  lines:['Phone · 26:10','What did they say?',
    'Open the last 30 seconds of dialogue on your phone. Each line has a timestamp, and the current line is highlighted as the show plays.',
    'This uses a text subtitle track from Jellyfin. It works without a scene scan.',
    'The phone shows three timestamped subtitle lines over the episode view.'],
  review:['Desktop · Review cast','Check a suggestion.',
    'Compare two moments from the episode with a suggested actor. Confirm the match, leave it unnamed or come back later.',
    'A confirmed match is shared with everyone using your installation. Automatic suggestions can be wrong.',
    'Two pending matches for Clotilde and Cora, with scene images beside the suggested cast photos.'],
  photos:['Phone · Review cast','Know the face, not the name?',
    'Choose by photo to see the cast alongside a scene. Look for a familiar character or filter by name before you confirm.',
    'Labels tell you whether a picture came from an approval, an automatic match or a cast portrait.',
    'A phone cast picker with character names, actor names and image sources.']
};
const choices=[...document.querySelectorAll('[data-view]')];
let active=0;
function choose(n){
  active=n;
  const link=choices[n],data=screens[link.dataset.view];
  choices.forEach((a,i)=>a.setAttribute('aria-pressed',String(i===n)));
  ['device','headline','description','note'].forEach((id,i)=>pick('#'+id).textContent=data[i]);
  pick('.display').classList.toggle('narrow',n===1||n===3);
  pick('.display').href=link.href;
  pick('#shot').alt=data[4];
  pick('#shot').src=link.href;
}
choices.forEach((link,i)=>{
  link.onclick=e=>{e.preventDefault();choose(i)};
  link.onkeydown=e=>{
    if(![' ','ArrowLeft','ArrowRight'].includes(e.key))return;
    e.preventDefault();
    choose((i+choices.length+(e.key===' '?0:e.key==='ArrowLeft'?-1:1))%choices.length);
    choices[active].focus();
  };
});
pick('#next').onclick=()=>choose((active+1)%choices.length);
const dialog=pick('dialog');
for(const link of document.querySelectorAll('.zoom')){
  link.onclick=e=>{
    if(!dialog.showModal||e.ctrlKey||e.metaKey)return;
    e.preventDefault();
    const img=dialog.querySelector('img');
    img.src=link.href;
    img.alt=link.querySelector('img').alt;
    dialog.setAttribute('aria-label',img.alt);
    dialog.showModal();
  };
}
dialog.onclick=()=>dialog.close();
