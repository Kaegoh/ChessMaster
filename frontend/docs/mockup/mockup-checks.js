window.addEventListener('load',()=>{const R=[];const ok=(n,c,x)=>R.push((c?'PASS ':'FAIL ')+n+(x!==undefined?' :: '+x:''));const ev=(el,t)=>el.dispatchEvent(new Event(t,{bubbles:true,cancelable:true}));
function fin(){const pre=document.createElement('pre');pre.id='T';pre.textContent=R.join('\n');document.body.appendChild(pre)}
try{
 let bad=0,kb=0;for(const g of GAMES){const ch=new Chess();for(let p=0;p<=Math.min(30,g.t.length);p++){if(posKey(ch)!==g.k.substr(p*11,11))kb++;if(p<g.t.length&&!ch.move(g.t[p])){bad++;break}}}
 ok('games replay + keys',bad===0&&kb===0,bad+' '+kb);
 const N0=GAMES.length;ok('game count',N0===1359,N0);
 $('#lineIn').value='e4 e5 Nf3 Nc6';ev($('#lineIn'),'input');ok('explorer line',X.st.next[0].san==='Bc4'&&$('#eco .name').textContent.includes("King's Knight"),X.st.cont);
 $$('#moves .mrow')[0].click();ok('row click',$('#eco .name').textContent.includes('Italian'));
 main.querySelector('[data-sq="g8"]').click();main.querySelector('[data-sq="f6"]').click();ok('board move',X.path[5]==='Nf6',X.path.join(' '));
 $('#xReset').click();
 q.value='e4 e5';ev(q,'input');ok('suggest line',items[0].sec==='Line'&&items[1].label==='2. Nf3');
 $('#advReset').click();$('#aTurnN').value='2';$('#aTurnC [data-v="black"]').click();$('#aTurnM').value='Nf6';ok('adv turn',updateAdvCount()>100,updateAdvCount());$('#advReset').click();
 // players
 location.hash='#/players';route();ok('players view',!$('#vPlayers').hidden&&$('#vHome').hidden&&$$('#vPlayers tr.click').length===25,$$('#vPlayers tr.click').length);
 const top=players()[0];ok('top player busy',top.n>=50,top.name+' '+top.n);
 $('#plQ').value=top.name.slice(0,3);ev($('#plQ'),'input');ok('players filter',$$('#vPlayers tr.click').length>=1&&$$('#vPlayers tr.click').length<25);
 location.hash='#/player/'+encodeURIComponent(top.name);route();
 ok('player page',!$('#vPlayer').hidden&&$('#vPlayer h1').textContent===top.name&&!!$('#vPlayer svg.chart polyline')&&$$('#pGames .gcard').length===8&&$$('#pGames .sq').length===512,$('#vPlayer .stats').textContent.slice(0,80));
 const rr=rec(playerRows(top.name));ok('record adds up',rr.w+rr.d+rr.l<=rr.n&&rr.n===top.n,JSON.stringify(rr));
 $$('#vPlayer tr.click')[0].click();ok('opening row → search',!$('#vHome').hidden&&G.mode==='search'&&$$('#gGrid .gcard').length>0,$('#gTitle').textContent+' '+$('#gChips').textContent);
 location.hash='#/player/nobody_here';route();ok('unknown player',/No player called/.test($('#vPlayer').textContent));
 q.value=top.name.slice(0,5);ev(q,'input');const pi=items.find(i=>i.sec==='Players');pi.go();route();ok('search → profile',!$('#vPlayer').hidden);
 // auth
 location.hash='#/playlists';route();ok('playlists wall',/Sign in or create/.test($('#vLists').textContent));
 $('#wallIn').click();ok('auth opens',$('#authModal').classList.contains('open'));
 $('#auUser').value='no';$('#auPass').value='password1';$('#auGo').click();ok('short username',/3 to 20/.test($('#auErr').textContent));$('#auUser').value='carl@example.com';$('#auGo').click();ok('bad username chars',/3 to 20/.test($('#auErr').textContent));
 $('#auUser').value='carl_k';$('#auGo').click();ok('unknown account',/Wrong username/.test($('#auErr').textContent));
 $('#authTabs [data-v="up"]').click();$('#auPass').value='short';$('#auGo').click();ok('short pw',/8 characters/.test($('#auErr').textContent));
 $('#auPass').value='password1';$('#auConf').value='password2';$('#auGo').click();ok('mismatch',/match/.test($('#auErr').textContent));
 $('#auConf').value='password1';$('#auGo').click();ok('registered + signed in',S.user&&S.user.name==='carl_k'&&!$('#authModal').classList.contains('open')&&/Sign out/.test($('#authSlot').textContent));
 $('#signOut').click();ok('signed out',!S.user&&/Sign in/.test($('#authSlot').textContent));
 $('#signIn').click();$('#authTabs [data-v="up"]').click();$('#auUser').value='Carl_K';$('#auPass').value=$('#auConf').value='password1';$('#auGo').click();ok('duplicate username',/is taken/.test($('#auErr').textContent));
 $('#authTabs [data-v="in"]').click();$('#auPass').value='wrongpass1';$('#auGo').click();ok('wrong pw',/Wrong username/.test($('#auErr').textContent));
 $('#auPass').value='password1';$('#auGo').click();ok('login works',!!S.user);
 // playlists CRUD
 location.hash='#/playlists';route();ok('empty lists',/No playlists yet/.test($('#vLists').textContent));
 $('#lNewName').value='Sharp Italians';ev($('#lNew'),'submit');ok('create list',S.lists.length===1&&$$('#vLists .lcard').length===1);
 const g1=GAMES[5],g2=GAMES[9];openGame(g1);$('#vSave').click();ok('save box',$('#saveBox').classList.contains('open')&&$$('#saveBox .chk').length===1);
 $('#saveBox .chk').click();ok('add to list',S.lists[0].items.length===1&&$('#saveBox .chk').classList.contains('on'));
 $('#saveNewName').value='Endgames';ev($('#saveNew'),'submit');ok('create from viewer',S.lists.length===2&&S.lists[1].items[0].gid===g1.id);
 openGame(g2);$('#vSave').click();$('#saveBox .chk').click();closeGame();
 location.hash='#/playlists/'+S.lists[0].id;route();ok('list detail',$$('#vLists .pitem').length===2&&$$('#vLists .pitem .sq').length===128,S.lists[0].items.length);
 const ta=$('#vLists textarea');ta.value='Watch the f7 sacrifice';ev(ta,'input');const noteItem=S.lists[0].items[0];
 $('#lName').value='Italian traps';ev($('#lName'),'change');ok('rename',S.lists[0].name==='Italian traps');
 $('#lDel [data-a="ask"]').click();ok('delete asks',/Delete this playlist/.test($('#lDel').textContent)&&S.lists.length===2);
 // upload CRUD
 location.hash='#/upload';route();$('#upSample').click();
 ok('pgn checked',UP.rows.length===3&&!UP.rows[0].err&&!UP.rows[1].err&&/Bxc7/.test(UP.rows[2].err),UP.rows.map(r=>r.err||'ok').join(' | '));
 $('#upAdd').click();ok('uploaded',GAMES.length===N0+2&&$$('#vUpload tr[data-id]').length===2&&GAMES[N0].end==='mate'&&GAMES[N0].op.length>3,GAMES[N0].eco+' '+GAMES[N0].op);
 const st=lineStats(GAMES,['f3','e5','g4']);ok('upload in explorer',st.hits.some(g=>g.up),st.hits.length);
 $('#upSample').click();ok('duplicate detected',UP.rows[0].dup&&UP.rows[1].dup);
 $('#vUpload [data-a="edit"]').click();const tr=$('#vUpload tr[data-id]');$('[data-f="w"]',tr).value='Ana K';$('[data-a="save"]',tr).click();ok('edit upload',GAMES[N0].w==='Ana K'&&/Ana K/.test($('#vUpload').textContent));
 const uidg=GAMES[N0].id;openGame(GAMES[N0]);$('#vSave').click();$('#saveBox .chk').click();closeGame();ok('upload in playlist',S.lists[0].items.some(i=>i.gid===uidg));
 location.hash='#/upload';route();$('#vUpload [data-a="del"]').click();$('#vUpload [data-a="yes"]').click();ok('delete upload',GAMES.length===N0+1&&!BYID.has(uidg)&&!S.lists[0].items.some(i=>i.gid===uidg)&&GAMES.every((g,i)=>g.i===i));
 location.hash='#/playlists/'+S.lists[0].id;route();$$('#vLists [data-a="rm"]')[1].click();ok('remove item',S.lists[0].items.length===1&&$$('#vLists .pitem').length===1);
 $('#lDel [data-a="ask"]').click();$('#lDel [data-a="yes"]').click();ok('delete list',S.lists.length===1);
 $('#signOut').click();location.hash='#/upload';route();ok('upload wall after sign out',/Sign in or create/.test($('#vUpload').textContent));
 location.hash='#explorer';route();ok('back home',!$('#vHome').hidden);
 // API log
 const has=(m,re,st)=>LOG.some(e=>e.method===m&&re.test(e.path)&&(!st||e.status===st));
 ok('log explorer',has('GET',/^\/api\/explorer\?fen=/,200));
 ok('log games + count',has('GET',/^\/api\/games\/count\?/)&&has('GET',/^\/api\/games\?.*sort=/));
 ok('log game detail',has('GET',/^\/api\/games\/[A-Za-z0-9]+$/));
 ok('log players',has('GET',/^\/api\/players\?/)&&has('GET',/^\/api\/players\/nobody_here$/,404));
 ok('log auth',has('POST',/\/auth\/register$/,201)&&has('POST',/\/auth\/register$/,409)&&has('POST',/\/auth\/login$/,401)&&has('POST',/\/auth\/login$/,200)&&has('POST',/\/auth\/logout$/,204));
 ok('log password masked',LOG.every(e=>!JSON.stringify(e.req||'').includes('password1')));
 ok('log auth body',LOG.some(e=>/register$/.test(e.path)&&e.req&&e.req.username==='carl_k'&&!('email' in e.req)));
 ok('log playlists crud',has('POST',/\/playlists$/,201)&&has('GET',/\/playlists$/)&&has('PATCH',/\/playlists\/l/)&&has('PUT',/\/playlists\/l\w+\/games\//)&&has('DELETE',/\/playlists\/l\w+\/games\//,204)&&has('DELETE',/\/playlists\/l\w+$/,204));
 ok('log uploads crud',has('POST',/\/uploads$/,200)&&has('POST',/\/uploads$/,201)&&has('PATCH',/\/games\/u/)&&has('DELETE',/\/games\/u/,204));
 $('#logBtn').click();ok('log drawer opens',$('#logd').classList.contains('open')&&$$('#logB .lrow').length===LOG.length&&/calls · average/.test($('#logSum').textContent),LOG.length+' entries');
 $('#logF [data-v="DELETE"]').click();renderLog();ok('log filter',$$('#logB .lrow').length>0&&$$('#logB .lrow').every(r=>r.textContent.includes('DELETE')),$$('#logB .lrow').length);
 $('#logB .lrow').click();ok('log row expands',!!$('#logB .ldet'));
 $('#logClear').click();ok('log clear',LOG.length===0&&/No calls yet/.test($('#logB').textContent));
 setTimeout(()=>{ok('note autosaved',noteItem.note==='Watch the f7 sacrifice',noteItem.note);fin()},700);return;
}catch(e){R.push('ERROR '+e.stack)}
fin()});
