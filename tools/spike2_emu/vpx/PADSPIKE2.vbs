' PADSPIKE2.vbs - the Visual Pinball system script for a table driven by the
' PAD Spike 2 emulator instead of Visual PinMAME.
'
' Loaded by a table script in place of controller.vbs + SEGA.VBS:
'
'     ExecuteGlobal GetTextFile("PADSPIKE2.vbs")
'     LoadVPM "01000000", "PADSPIKE2.vbs", 3.10
'
' It loads VPX's own core.vbs and VPMKeys.vbs (so cvpmBallStack, cvpmMagnet,
' vpmTimer, vpmNudge, vpmFlips and the key handlers all work unchanged), then
' creates the PAD.Controller COM object, which core.vbs drives exactly as it
' would drive VPinMAME.Controller: Switch(n) in, ChangedLamps and
' ChangedSolenoids out.
'
' NUMBERING. A Spike 2 machine has no Whitestar switch matrix, so every number
' a table script hands the controller is in ONE convention:
'
'     switch   1000 + <Spike 2 switch id>        (switch_list.txt's `id`)
'     lamp     1000 + <node> * 100 + <LED index>  (led_io.txt)
'     solenoid the SMALL number the title's .vpxmap.json gives the coil:
'              core.vbs indexes SolCallback(68) and friends by it, so a
'              coil cannot be named 1000+; the flippers keep core.vbs's own
'              sLRFlipper 46 / sLLFlipper 48 / sULFlipper 36 / sURFlipper 34.
'
' A switch or lamp number below 1000 is looked up in the title's .vpxmap.json,
' for a table kept on its original numbering. The constants below are
' godzilla_le's cabinet; another title overrides them in its own table script
' before LoadVPM (they are Dim, not Const, for exactly that reason).

Option Explicit

' A line in %TEMP%\padspike2.log for each step of the load: a MsgBox stops
' the table, a log does not, and the controller's own log is right beside it.
Sub PadLog(msg)
	On Error Resume Next
	Dim fso, f
	Set fso = CreateObject("Scripting.FileSystemObject")
	Set f = fso.OpenTextFile(fso.GetSpecialFolder(2) & "\padspike2.log", 8, True)
	f.WriteLine Now & " " & msg
	f.Close
End Sub

' core.vbs is loaded from LoadVPM, NOT here. This file runs at the top of the
' table script, before its Consts, and core.vbs's load-time
' `IsEmpty(Eval("BallSize"))` brings an undefined BallSize into being - so
' the table's own `Const BallSize = 50` a few lines later died of "Name
' redefined", and with it everything after it. controller.vbs + SEGA.VBS
' load core.vbs from LoadVPM for the same reason.
Private Sub LoadCore
	Dim t
	On Error Resume Next
	t = GetTextFile("core.vbs")
	PadLog "GetTextFile(core.vbs): err=" & Err.Number & " " & Err.Description & " len=" & Len(t) & " head=" & Replace(Left(t, 80), vbCrLf, "|")
	If Err Then MsgBox "PADSPIKE2.vbs: GetTextFile(core.vbs) failed: " & Err.Description : Exit Sub
	ExecuteGlobal t
	PadLog "core.vbs executed: err=" & Err.Number & " " & Err.Description
	If Err Then MsgBox "PADSPIKE2.vbs: core.vbs raised " & Err.Number & ": " & Err.Description & " (" & Err.Source & ")" : Exit Sub
	t = GetTextFile("VPMKeys.vbs")
	If Err Then MsgBox "PADSPIKE2.vbs: GetTextFile(VPMKeys.vbs) failed: " & Err.Description : Exit Sub
	ExecuteGlobal t
	PadLog "VPMKeys.vbs executed: err=" & Err.Number & " " & Err.Description
	If Err Then MsgBox "PADSPIKE2.vbs: VPMKeys.vbs raised " & Err.Number & ": " & Err.Description : Exit Sub
End Sub

' ---- what controller.vbs would have defined (the table uses SoundFX and the
' DOF constants). `Controller` itself is core.vbs's Dim.
Const DOFContactors = 1
Const DOFKnocker = 2
Const DOFChimes = 3
Const DOFBell = 4
Const DOFGear = 5
Const DOFShaker = 6
Const DOFFlippers = 7
Const DOFTargets = 8
Const DOFDropTargets = 9
Const DOFOff = 0
Const DOFOn = 1
Const DOFPulse = 2
Dim B2SOn : B2SOn = False
Dim B2SOnALT : B2SOnALT = False
' the backglass (PAD-852). controller.vbs's LoadVPM makes `Controller` a
' B2S.Server, which runs VPinMAME inside itself and shows the .directb2s;
' here `Controller` is PAD.Controller, so B2S.Server runs beside it as
' B2SController - controller.vbs's own two-controller (LoadVPMALT) way.
' B2SOn stays False: `Controller.B2S...` calls would reach PAD.Controller.
' PadB2SName is the table's own ROM name, which the patch keeps: the name
' B2S and DOF know the table by. B2SOff = True before LoadVPM: none.
Dim B2SController
Dim B2SOff : B2SOff = False
Dim PadB2SName : PadB2SName = ""

' ---- DOF (PAD-879). Under VPinMAME B2S.Server runs the ROM and its DOF
' plugin hears every solenoid, lamp and switch; beside PAD.Controller it hears
' only what the script hands it. So PAD.Controller hosts DOF itself, fed the
' machine's coils, lights and switches in the ROM's own numbers (the
' .vpxmap.json read backwards), and the script's DOF calls go there too. It
' is started before B2S.Server, so it opens the cabinet's devices first.
' PadDOFOn: it is up. DOFeffects: controller.vbs's sound-or-toy settings
' (0 sound, 1 toy, 2 both), honoured only while a toy can answer.
Dim DOFeffects(9)
Dim PadDOFOn : PadDOFOn = False
Function SoundFX(Sound, Effect)
	If PadDOFOn And (Effect = 0 Or DOFeffects(Effect) = 1) Then
		SoundFX = ""
	Else
		SoundFX = Sound
	End If
End Function
Function SoundFXDOF(Sound, DOFevent, State, Effect)
	SoundFXDOF = Sound
	If DOFeffects(Effect) = 1 Or DOFeffects(Effect) = 2 Then
		If PadDOFOn And DOFeffects(Effect) = 1 Then SoundFXDOF = ""
		DOF DOFevent, State
	End If
End Function
Function SoundFXDOFALT(Sound, DOFevent, State, Effect)
	SoundFXDOFALT = SoundFXDOF(Sound, DOFevent, State, Effect)
End Function
Sub DOF(DOFevent, State)
	If PadDOFOn Then
		If State = 2 Then
			Controller.PadDOF "E", DOFevent, 1 : Controller.PadDOF "E", DOFevent, 0
		Else
			Controller.PadDOF "E", DOFevent, State
		End If
	ElseIf B2SOnALT Then
		If State = 2 Then
			B2SController.B2SSetData DOFevent, 1 : B2SController.B2SSetData DOFevent, 0
		Else
			B2SController.B2SSetData DOFevent, State
		End If
	End If
End Sub
Sub DOFALT(DOFevent, State) : DOF DOFevent, State : End Sub

' ---- the controller. The VPM version string and the driver version are what
' core.vbs and LoadVPM's callers compare against. GameOnSolenoid is the
' controller's synthetic "flippers armed" solenoid (the .vpxmap.json's
' game_on): with UseSolenoids=2 core.vbs flips from the key the moment it is
' on, as on the machine, where the board fires the flipper from its button.
Const GameOnSolenoid = 40
Sub LoadVPM(VPMver, VBSfile, VBSver)
	LoadCore
	Set vpmShowDips = GetRef("padNoDips")
	On Error Resume Next
	Set Controller = CreateObject("PAD.Controller")
	PadLog "CreateObject(PAD.Controller): err=" & Err.Number & " " & Err.Description & " IsObject=" & IsObject(Controller)
	If Err Then MsgBox "Can't load PAD.Controller: register it with" & vbNewLine & _
		"  python tools\spike2_emu\vpx\padcontroller.py --register" & vbNewLine & Err.Description
	If VPinMAMEDriverVer < VBSver Or Err Then MsgBox "PADSPIKE2.vbs ver " & VBSver & " or higher required."
	PadStartDOF
	PadStartB2S
	vpmSystemHelp = "Stern Spike 2 (PAD emulator) keys:" & vbNewLine &_
	  vpmKeyName(keyInsertCoin1)  & vbTab & "Left Coin"       & vbNewLine &_
	  vpmKeyName(keyInsertCoin2)  & vbTab & "Center Coin"     & vbNewLine &_
	  vpmKeyName(keyInsertCoin3)  & vbTab & "Right Coin"      & vbNewLine &_
	  vpmKeyName(keyBlack)        & vbTab & "Service Back"    & vbNewLine &_
	  vpmKeyName(keyGreen)        & vbTab & "Service Minus"   & vbNewLine &_
	  vpmKeyName(keyRed)          & vbTab & "Service Plus"    & vbNewLine &_
	  vpmKeyName(keyEnter)        & vbTab & "Service Select"  & vbNewLine &_
	  "Arrow keys"                & vbTab & "Up Minus, Down Plus, Left Back, Right Select" & vbNewLine &_
	  vpmKeyName(keySlamDoorHit)  & vbTab & "Slam Tilt"
End Sub

' ---- cabinet switches, Spike 2 godzilla_le ids + 1000 (switch_list.txt)
Dim swStartButton   : swStartButton   = 1036  ' Start Button
Dim swTilt          : swTilt          = 1038  ' Tilt Pendulum
Dim swSlamTilt      : swSlamTilt      = 1045  ' Slam Tilt
Dim swCoin1         : swCoin1         = 1039  ' Left Coin
Dim swCoin2         : swCoin2         = 1040  ' Center Coin
Dim swCoin3         : swCoin3         = 1041  ' Right Coin
Dim swLaunch        : swLaunch        = 1034  ' Action Button (ball launch)
Dim swLRFlip        : swLRFlip        = 1059  ' Right Flipper Button
Dim swLLFlip        : swLLFlip        = 1060  ' Left Flipper Button
Dim swULFlip        : swULFlip        = 1061  ' Up Left Flip Button
Dim swURFlip        : swURFlip        = 0     ' none on this title
' the coin door's four service buttons on VPM's 7 8 9 0, in the coin door's
' order (Back, Minus, Plus, Select), so a first boot's Guided Setup can be
' walked from the table (PAD-882). The numbers are the controller's SERVICE
' ones: it finds each button's id in the title's own switch table, because
' Godzilla's 1028 is another title's Service Select.
Dim swSvcBack       : swSvcBack       = 9011  ' Service Back
Dim swSvcMinus      : swSvcMinus      = 9010  ' Service Minus
Dim swSvcPlus       : swSvcPlus       = 9009  ' Service Plus
Dim swSvcSelect     : swSvcSelect     = 9008  ' Service Select
' kept for tables patched before PAD-882, whose scripts still set them
Dim swBlack, swGreen, swRed
' never touch the coin door interlock: open = no 48 V for every coil
Dim swMemoryProtect : swMemoryProtect = 0

' ---- the keyboard. core.vbs's KeyDownHandler/KeyUpHandler call these and
' leave them to the system script (sega.vbs defines Whitestar's); the table
' script calls the handlers from Table1_KeyDown/KeyUp.
' The upper flippers follow VPMKeys.vbs's keyStagedFlipperL/R, which are the
' flipper keys themselves unless a table sets them: the machine's button
' closes both its switches, so the left key flips the upper left flipper too
' (PAD-878). Visual Pinball's own StagedLeftFlipperKey is Left Windows by
' default, and reading it left Godzilla's third flipper on a key nobody holds.
' PAD: the arrow keys on the coin door's buttons (vpxshadow.py, PAD-1482):
' Up Minus, Down Plus, Left Back, Right Select. An arrow Visual Pinball
' has for one of its own keys stays its own.
Function PadArrow(ByVal k)
	PadArrow = 0
	Select Case k
		Case 200 PadArrow = 9010   ' Up: Service Minus
		Case 208 PadArrow = 9009   ' Down: Service Plus
		Case 203 PadArrow = 9011   ' Left: Service Back
		Case 205 PadArrow = 9008   ' Right: Service Select
		Case Else Exit Function
	End Select
	Dim n, v
	On Error Resume Next
	For Each n In Array("LeftFlipperKey", "RightFlipperKey", "StagedLeftFlipperKey", "StagedRightFlipperKey", "LeftMagnaSave", "RightMagnaSave", "PlungerKey", "StartGameKey", "AddCreditKey", "AddCreditKey2", "LockbarKey", "LeftTiltKey", "RightTiltKey", "CenterTiltKey", "MechanicalTilt")
		v = Empty : v = Eval(n)
		If v = k Then PadArrow = 0
	Next
	On Error Goto 0
End Function

Function vpmKeyDown(ByVal keycode)
	vpmKeyDown = True ' Assume we handle the key
	Dim stagedFlipperL, stagedFlipperR
	If keyStagedFlipperL & "" = "" Then stagedFlipperL = -1 Else stagedFlipperL = keyStagedFlipperL
	If keyStagedFlipperR & "" = "" Then stagedFlipperR = -1 Else stagedFlipperR = keyStagedFlipperR
	With Controller
		Select Case keycode
			Case LeftFlipperKey
				.Switch(swLLFlip) = True : vpmKeyDown = False : vpmFlips.FlipL True
				If keycode = stagedFlipperL Then
					vpmFlips.FlipUL True
					If vpmFlips.FlipperSolNumber(2) <> 0 Then .Switch(swULFlip) = True
				End If
			Case RightFlipperKey
				.Switch(swLRFlip) = True : vpmKeyDown = False : vpmFlips.FlipR True
				If keycode = stagedFlipperR Then
					vpmFlips.FlipUR True
					If vpmFlips.FlipperSolNumber(3) <> 0 And swURFlip <> 0 Then .Switch(swURFlip) = True
				End If
			Case stagedFlipperL vpmFlips.FlipUL True : If vpmFlips.FlipperSolNumber(2) <> 0 Then .Switch(swULFlip) = True
			Case stagedFlipperR vpmFlips.FlipUR True : If vpmFlips.FlipperSolNumber(3) <> 0 And swURFlip <> 0 Then .Switch(swURFlip) = True
			Case keyInsertCoin1  vpmTimer.AddTimer 750,"vpmTimer.PulseSw swCoin1'" : If Not IsEmpty(Eval("SCoin")) Then Playsound SCoin
			Case keyInsertCoin2  vpmTimer.AddTimer 750,"vpmTimer.PulseSw swCoin2'" : If Not IsEmpty(Eval("SCoin")) Then Playsound SCoin
			Case keyInsertCoin3  vpmTimer.AddTimer 750,"vpmTimer.PulseSw swCoin3'" : If Not IsEmpty(Eval("SCoin")) Then Playsound SCoin
			Case StartGameKey    .Switch(swStartButton) = True
			Case keyBlack        .Switch(swSvcBack)     = True
			Case keyGreen        .Switch(swSvcMinus)    = True
			Case keyRed          .Switch(swSvcPlus)     = True
			Case keyEnter        .Switch(swSvcSelect)   = True
			Case keySlamDoorHit  .Switch(swSlamTilt)    = True
			Case keyBangBack     vpmNudge.DoMechTilt
			Case Else
				If PadArrow(keycode) Then .Switch(PadArrow(keycode)) = True Else vpmKeyDown = False
		End Select
	End With
End Function

Function vpmKeyUp(ByVal keycode)
	vpmKeyUp = True ' Assume we handle the key
	Dim stagedFlipperL, stagedFlipperR
	If keyStagedFlipperL & "" = "" Then stagedFlipperL = -1 Else stagedFlipperL = keyStagedFlipperL
	If keyStagedFlipperR & "" = "" Then stagedFlipperR = -1 Else stagedFlipperR = keyStagedFlipperR
	With Controller
		Select Case keycode
			Case LeftFlipperKey
				.Switch(swLLFlip) = False : vpmKeyUp = False : vpmFlips.FlipL False
				If keycode = stagedFlipperL Then
					vpmFlips.FlipUL False
					If vpmFlips.FlipperSolNumber(2) <> 0 Then .Switch(swULFlip) = False
				End If
			Case RightFlipperKey
				.Switch(swLRFlip) = False : vpmKeyUp = False : vpmFlips.FlipR False
				If keycode = stagedFlipperR Then
					vpmFlips.FlipUR False
					If vpmFlips.FlipperSolNumber(3) <> 0 And swURFlip <> 0 Then .Switch(swURFlip) = False
				End If
			Case stagedFlipperL vpmFlips.FlipUL False : If vpmFlips.FlipperSolNumber(2) <> 0 Then .Switch(swULFlip) = False
			Case stagedFlipperR vpmFlips.FlipUR False : If vpmFlips.FlipperSolNumber(3) <> 0 And swURFlip <> 0 Then .Switch(swURFlip) = False
			Case StartGameKey    .Switch(swStartButton) = False
			Case keyBlack        .Switch(swSvcBack)     = False
			Case keyGreen        .Switch(swSvcMinus)    = False
			Case keyRed          .Switch(swSvcPlus)     = False
			Case keyEnter        .Switch(swSvcSelect)   = False
			Case keySlamDoorHit  .Switch(swSlamTilt)    = False
			Case keyShowOpts     .Pause = True : vpmShowOptions : .Pause = False
			Case keyShowKeys     .Pause = True : vpmShowHelp : .Pause = False
			Case keyAddBall      .Pause = True : vpmAddBall  : .Pause = False
			Case keyReset        .Stop : BeginModal : .Run : vpmTimer.Reset : EndModal
			Case Else
				If PadArrow(keycode) Then .Switch(PadArrow(keycode)) = False Else vpmKeyUp = False
		End Select
	End With
End Function

' Visual Pinball's ForceDisableB2S setting or the table's B2SOff: no B2S,
' and so (as controller.vbs) no DOF either
Private Function PadB2SDisabled
	Dim off
	off = 0
	On Error Resume Next
	If VPBuildVersion >= 10704 Then off = CInt(Setting("Controller", "ForceDisableB2S"))
	Err.Clear
	If B2SOff Then off = 1
	PadB2SDisabled = (off <> 0)
End Function

' PAD-1910: is a name there yet? Eval of a name the table has not declared
' yet brings it into being, and the table's own Const for it a few lines on
' then dies of "Name redefined", with everything after it (a table that sets
' cGameName after LoadVPM stopped on "Can't start Game ... Variable is
' undefined"). Checked under Option Explicit, which leaves nothing behind.
Private Function PadDefined(n)
	Dim t
	PadDefined = False
	On Error Resume Next
	Execute "Option Explicit" & vbNewLine & "t = TypeName(" & n & ")"
	If Err.Number = 0 Then PadDefined = True
	Err.Clear
End Function

' the name the backglass and DOF know the table by: the ROM's (PadB2SName)
Private Function PadB2SGameName
	On Error Resume Next
	PadB2SGameName = PadB2SName
	If PadB2SGameName = "" And PadDefined("cGameName") Then PadB2SGameName = Eval("cGameName")
	Err.Clear
End Function

' DOF: controller.vbs's sound-or-toy settings, then PAD.Controller's DOF
' host for the table's ROM name. No DOF installed: no toys, and nothing else
' changes (the sounds all play).
Private Sub PadStartDOF
	Dim i, keys, sh, e
	keys = Array("", "DOFContactors", "DOFKnocker", "DOFChimes", "DOFBell", "DOFGear", _
		"DOFShaker", "DOFFlippers", "DOFTargets", "DOFDropTargets")
	On Error Resume Next
	If VPBuildVersion < 10704 Then Set sh = CreateObject("WScript.Shell")
	For i = 1 To 9
		Err.Clear
		If VPBuildVersion >= 10704 Then
			DOFeffects(i) = CInt(Setting("Controller", keys(i)))
		Else
			DOFeffects(i) = sh.RegRead("HKCU\Software\Visual Pinball\Controller\" & keys(i))
		End If
		If Err Then DOFeffects(i) = Empty   ' unset: sound only, as controller.vbs
	Next
	Err.Clear
	If PadB2SDisabled Then PadLog "DOF: off (ForceDisableB2S or B2SOff)" : Exit Sub
	PadDOFOn = CBool(Controller.PadDOFInit(PadB2SGameName, _
		CreateObject("Scripting.FileSystemObject").GetAbsolutePathName(".") & "\" & PadB2SGameName & ".vpx"))
	e = Err.Number & " " & Err.Description
	If Err Then PadDOFOn = False
	Err.Clear
	PadLog "DOF: " & PadDOFOn & " for " & PadB2SGameName & " err=" & e
End Sub

' ---- the backglass: B2S.Server beside the controller, unless Visual
' Pinball's ForceDisableB2S setting or the table's B2SOff says not (as
' controller.vbs). No B2S installed: no backglass, and nothing else changes.
Private Sub PadStartB2S
	Dim name, e
	On Error Resume Next
	If PadB2SDisabled Then PadLog "B2S.Server: off (ForceDisableB2S or B2SOff)" : Exit Sub
	name = PadB2SGameName
	Err.Clear
	Set B2SController = CreateObject("B2S.Server")
	If Err Then PadLog "B2S.Server: none (" & Err.Description & ") - no backglass" : Err.Clear : Exit Sub
	B2SController.B2SName = name
	B2SController.Run
	e = Err.Number & " " & Err.Description   ' PadLog's return clears Err
	If Err = 0 Then B2SOnALT = True
	Err.Clear
	PadLog "B2S.Server: started as " & name & " err=" & e
	' PAD-1304: PAD.Controller lights the backglass's bulbs the kit names for
	' BACKBOX GI (an older controller has no PadB2S: nothing changes)
	If B2SOnALT Then Controller.PadB2S B2SController
	Err.Clear
End Sub

' the table's exit sub calls this beside Controller.Stop (the patch puts it there)
Sub PadStopB2S
	On Error Resume Next
	Controller.PadB2SFinish
	If IsObject(B2SController) Then B2SController.Stop
	B2SOnALT = False
	If PadDOFOn Then Controller.PadDOFFinish
	PadDOFOn = False
End Sub

' no DIP switches on a Spike 2 machine: its settings are the game's own menu
' (vpmShowDips is core.vbs's Dim, so LoadVPM points it here after LoadCore)
Private Sub padNoDips : End Sub

' ---- flipper coils. core.vbs owns sLLFlipper (48), sLRFlipper (46),
' sULFlipper (36) and sURFlipper (34) as Consts, and vpmFlips is built on
' them, so they stay: the title's .vpxmap.json `solenoid_aliases` names the
' Spike 2 coil each of those numbers stands for (godzilla_le: 48 = LEFT
' FLIPPER 8/5, 46 = RIGHT FLIPPER 8/0, 36 = UP LEFT FLIP 8/6) and the
' controller reports the coil under both its alias and its 1000+ number.
