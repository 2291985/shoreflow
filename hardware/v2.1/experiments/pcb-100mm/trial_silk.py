import pcbnew
from pathlib import Path
p=Path(__file__).parent/'water_flow_sync_v2_1.kicad_pcb'
b=pcbnew.LoadBoard(str(p))
f=next(f for f in b.GetFootprints() if f.GetReference()=='J1')
for g in list(f.GraphicalItems()):
 if g.GetLayer()==pcbnew.F_SilkS and max(g.GetStart().x,g.GetEnd().x)>pcbnew.FromMM(99.8):
  f.Remove(g)
pcbnew.SaveBoard(str(p),b)
print('Removed three J1 outer silkscreen segments from trial')
