// PAD-2159 test fixture: a few lines a game puts on screen, and some it doesn't.
public class Hud {
    public string text;
    public void ShowMessage(string m) { text = m; }
    public void SetTitle(string t) { text = t; }
    public void PlaySound(string s) { }
    public static void Log(string s) { }
    public void Run(int score) {
        ShowMessage("EXTRA BALL!");
        SetTitle("JACKPOT " + score.ToString());
        text = string.Format("{0} POINTS FOR THE SUPER JACKPOT", score);
        PlaySound("sfx_jackpot");
        Log("Jackpot awarded to the player");
        ShowMessage("MULTIBALL\nSHOOT THE RAMPS");
    }
}
