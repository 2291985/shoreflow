The Velocity at the surface level was not measured with MFPRO in a few transects. Specifically, in transects 24-26 and 28-30. 
Thus, in those transects, in the .mat file it appears vel_surf=0 (0 is assigned by OTT MFpro when velocity is not measured), becasue only velocity at 0.2 times of depth was meausured.
Thus in the paper, the velocity at the following indexes is obtained from velocity at 0.2 
vel_surf(24)=vel_0_2(24);
vel_surf(25)=vel_0_2(25);
vel_surf(26)=vel_0_2(26);
vel_surf(28)=vel_0_2(28);
vel_surf(29)=vel_0_2(29);
vel_surf(30)=vel_0_2(30); 