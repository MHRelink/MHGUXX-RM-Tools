-- Test-only. Set the species and mod.ini dependency together for another port.
local species = 261
local paired = false
local action, hp, t, parts = -1, -1, 0, nil
local function record(e, tick)
 rm.log("info",string.format("hunt t=%d id=%d ev=%d act=%d hp=%d a=%d b=%d c=%d d=%d",
  tick,e.species,e.event,e.action,e.hp,e.args[1] or 0,e.args[2] or 0,e.args[3] or 0,e.args[4] or 0))
end
assert(rm.register_controller_v1(nil,nil,function(e)
 if paired and e.species == 5 then
  if e.event == 1 or e.event == 51 then record(e, 0) end
  return
 end
 if e.species ~= species then return end
 if e.event == 5 then
  t=t+1
  if action==e.action and hp==e.hp then return end
  action,hp=e.action,e.hp
 elseif e.event == 34 then
  local key=table.concat(e.args,",")
  if parts==key then return end
  parts=key
 elseif e.event == 1 then
  action,hp,t,parts=-1,-1,0,nil
 end
 record(e, t)
end))
local other = paired and ',{"id":5,"slots":[],"hooks":[1,51]}' or ""
assert(rm.register_content(string.format([[{"monster_overrides":[{"id":%d,"slots":[],"hooks":[1,3,5,6,23,25,34,51,53,55,56,63]}%s]}]],species,other)))
