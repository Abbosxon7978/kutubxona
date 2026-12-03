// Pleylistdagi barcha qismlarni sahifada tugma qilib ko'rsatadi
(function(){
  var pl=document.getElementById("pl"),grids=document.querySelectorAll(".tracks");if(!pl||!grids.length)return;
  var player=null,ready=false,curList=grids[0].dataset.list,loaded=curList,pend=-1;
  function mark(list,i){document.querySelectorAll(".tracks button").forEach(function(b){b.classList.toggle("on",b.parentNode.dataset.list===list&&+b.dataset.i===i)})}
  function play(list,i){curList=list;mark(list,i);
    if(ready&&list===loaded&&player.playVideoAt){player.playVideoAt(i)}
    else{loaded=list;ready=false;pend=i;pl=document.getElementById("pl");pl.src="https://www.youtube-nocookie.com/embed/videoseries?list="+list+"&index="+i+"&autoplay=1&enablejsapi=1";if(window.YT&&YT.Player)bind()}
    pl.scrollIntoView({behavior:"smooth",block:"center"})}
  grids.forEach(function(g){var n=+g.dataset.n,h="";for(var i=0;i<n;i++)h+='<button type="button" data-i="'+i+'">'+(i+1)+'</button>';g.innerHTML=h;
    g.addEventListener("click",function(e){var b=e.target.closest("button");if(b)play(g.dataset.list,+b.dataset.i)})});
  mark(curList,0);
  function bind(){player=new YT.Player("pl",{events:{
    onReady:function(){ready=true;if(pend>=0){var j=pend;pend=-1;player.playVideoAt(j)}},
    onStateChange:function(){try{var i=player.getPlaylistIndex();if(i>=0)mark(curList,i)}catch(e){}}}})}
  window.onYouTubeIframeAPIReady=bind;
  var s=document.createElement("script");s.src="https://www.youtube.com/iframe_api";document.head.appendChild(s);
})();
