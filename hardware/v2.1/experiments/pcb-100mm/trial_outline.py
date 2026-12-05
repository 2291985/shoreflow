import pcbnew
import generate_v2_1_pcb as gen
p=gen.ROOT / 'water_flow_sync_v2_1.kicad_pcb'
b=pcbnew.LoadBoard(str(p))
for d in list(b.GetDrawings()):
    if d.GetLayer()==pcbnew.Edge_Cuts: b.Remove(d)
gen.BOARD_W=100.0
gen.add_board_outline(b)
pcbnew.SaveBoard(str(p),b)
print('Saved 100 mm trial outline')
