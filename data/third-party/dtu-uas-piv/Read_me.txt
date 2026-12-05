Directories contain .mat files, which contains velocity data (they can be opened in MATLAB programming environment), and videos used for PIV
A couple of additional read_me files  can be found in the directories (e.g. MFPRO_readme.txt in Krokån directory) with additional speficic info for that survey.  


MFpro file contains OTT MF pro observations:
	left_or_right: measurements start from left or right marker (typically left)
	distance: distance from  marker (typically left marker)
	exposure_time: sampling time in seconds
	vel_surf: surface velocity measured with OTT MF pro (velocity measured as close as posssible to the surface)
	vel_0_2: velocity measured at 0.2 times of depth. Not USED IN PAPER.
	KsMFpro_joint_est: Estimated Manning number. NOT USED IN PAPER.
	vsurf_from_manning: Surface velocity estimated with  Manning number from velocity measurements at 0.2, 0.6, 0.8 and bed level. NOT USED IN PAPER.
	
	
ADCP files contains ADCP measurements:
	vel_surf: surface velocity measured with ADCP (velocity measured as close as posssible to the surface, ADCP can measured only 20 cm below surface)
	left_or_right: measurements start from left or right marker (typically left)
	distance: distance from  marker (typically left marker)
	
	
PIV file contains PIV estimates (obtained from PIVlab): 
 distance_UAV_in_XS: distance from  marker (left marker)	
	v_surface_UAV: PIV surface velocity estimates
	std_PIVLAB: spatial standard deviation of the PIV observations along the river course (ROI has a length of typically 5 meters)
	depth_AT_Vsurf: water depth at each observation. NOT USED IN PAPER.
	
SVR file contains OTT SVR100 estimates: 
 distance_UAV_in_XS: distance from  marker (left marker)	of the SVR100 hovering point
	v_surface_UAV: SVR surface velocity estimates
	std_SVR100: standard deviation of the SVR observations retrieved at that specific hovering point
	depth_AT_Vsurf: water depth at each observation. NOT USED IN PAPER.
