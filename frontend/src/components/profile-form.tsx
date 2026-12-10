import { useState } from "react";
import type { FormEvent } from "react";
import { CircleAlert, Save } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { accountApi, accountErrorMessage, type Profile } from "@/lib/account";

const selectClass =
  "h-9 w-full rounded-md border border-input bg-transparent px-3 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50";

function splitTerms(value: string) {
  return value.split(",").map((item) => item.trim()).filter(Boolean);
}

export function ProfileForm({ profile, onSaved }: { profile: Profile; onSaved: (profile: Profile) => void }) {
  const [sex, setSex] = useState(profile.sex);
  const [birthYear, setBirthYear] = useState(String(profile.birth_year));
  const [height, setHeight] = useState(String(profile.height_cm));
  const [weight, setWeight] = useState(String(profile.weight_kg));
  const [activity, setActivity] = useState(profile.activity_level);
  const [goal, setGoal] = useState(profile.goal);
  const [diet, setDiet] = useState(profile.diet_pattern);
  const [allergies, setAllergies] = useState(profile.allergies.join(", "));
  const [dislikes, setDislikes] = useState(profile.dislikes.join(", "));
  const [timezone, setTimezone] = useState(profile.timezone);
  const [notes, setNotes] = useState(profile.medical_notes ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      const updated = await accountApi.saveProfile({
        sex, birth_year: Number(birthYear), height_cm: Number(height), weight_kg: Number(weight),
        activity_level: activity, goal, diet_pattern: diet,
        allergies: splitTerms(allergies), dislikes: splitTerms(dislikes),
        medical_notes: notes.trim() || null, timezone: timezone.trim(),
      });
      onSaved(updated);
      setSaved(true);
    } catch (failure) {
      setError(accountErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="grid gap-5 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]" onSubmit={submit}>
      <Card>
        <CardHeader>
          <CardTitle>Profile</CardTitle>
          <CardDescription>
            Used to compute energy and macro targets. Targets are recalculated by Python, not by this page.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="sex">Sex</Label>
              <select id="sex" className={selectClass} value={sex} onChange={(event) => setSex(event.target.value as Profile["sex"])}>
                <option value="female">Female</option>
                <option value="male">Male</option>
                <option value="other">Other / prefer not to say</option>
              </select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="birth-year">Birth year</Label>
              <Input id="birth-year" type="number" min={1900} max={2012} required value={birthYear}
                onChange={(event) => setBirthYear(event.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="height">Height (cm)</Label>
              <Input id="height" type="number" min={100} max={250} step="0.5" required value={height}
                onChange={(event) => setHeight(event.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="weight">Weight (kg)</Label>
              <Input id="weight" type="number" min={30} max={300} step="0.1" required value={weight}
                onChange={(event) => setWeight(event.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="activity">Activity</Label>
              <select id="activity" className={selectClass} value={activity}
                onChange={(event) => setActivity(event.target.value as Profile["activity_level"])}>
                <option value="sedentary">Sedentary</option>
                <option value="light">Light</option>
                <option value="moderate">Moderate</option>
                <option value="active">Active</option>
                <option value="very_active">Very active</option>
              </select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="goal">Goal</Label>
              <select id="goal" className={selectClass} value={goal}
                onChange={(event) => setGoal(event.target.value as Profile["goal"])}>
                <option value="lose">Lose weight</option>
                <option value="maintain">Maintain</option>
                <option value="gain">Gain weight</option>
              </select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="diet">Diet pattern</Label>
              <select id="diet" className={selectClass} value={diet}
                onChange={(event) => setDiet(event.target.value as Profile["diet_pattern"])}>
                <option value="omnivore">Omnivore</option>
                <option value="vegetarian">Vegetarian</option>
                <option value="vegan">Vegan</option>
                <option value="eggetarian">Eggetarian</option>
                <option value="pescatarian">Pescatarian</option>
              </select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="timezone">Timezone</Label>
              <Input id="timezone" value={timezone} required onChange={(event) => setTimezone(event.target.value)} />
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="allergies">Allergies</Label>
              <Input id="allergies" placeholder="dairy, nuts" value={allergies}
                onChange={(event) => setAllergies(event.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="dislikes">Dislikes</Label>
              <Input id="dislikes" placeholder="mushroom, okra" value={dislikes}
                onChange={(event) => setDislikes(event.target.value)} />
            </div>
          </div>

          <div className="flex flex-col gap-1.5">
            <Label htmlFor="notes">Notes for the diet plan (optional)</Label>
            <Input id="notes" maxLength={500} value={notes} onChange={(event) => setNotes(event.target.value)} />
          </div>

          {error && (
            <Alert variant="destructive">
              <CircleAlert aria-hidden="true" />
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}
          <div className="flex items-center gap-3">
            <Button type="submit" disabled={busy}>
              <Save aria-hidden="true" /> {busy ? "Saving…" : "Save profile"}
            </Button>
            {saved && <span className="text-sm text-muted-foreground" role="status">Saved. Targets updated.</span>}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Daily targets</CardTitle>
          <CardDescription>{profile.targets.version} · computed from the saved profile</CardDescription>
        </CardHeader>
        <CardContent>
          <dl className="grid grid-cols-2 gap-4">
            {[
              ["Energy", profile.targets.kcal, "kcal"],
              ["Protein", profile.targets.protein_g, "g"],
              ["Carbohydrate", profile.targets.carb_g, "g"],
              ["Fat", profile.targets.fat_g, "g"],
              ["Fibre", profile.targets.fibre_g, "g"],
              ["BMR", profile.targets.bmr, "kcal"],
            ].map(([label, value, unit]) => (
              <div key={String(label)}>
                <dt className="text-xs text-muted-foreground">{label}</dt>
                <dd className="text-lg font-semibold tabular-nums">{Number(value).toFixed(0)} <small className="text-xs font-medium text-muted-foreground">{unit}</small></dd>
              </div>
            ))}
          </dl>
          {profile.targets.notes.length > 0 && (
            <ul className="mt-4 list-disc pl-5 text-xs leading-relaxed text-muted-foreground">
              {profile.targets.notes.map((note) => <li key={note}>{note}</li>)}
            </ul>
          )}
          <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
            Mifflin-St Jeor estimate with an activity factor and a goal adjustment. It is a planning
            figure, not medical advice.
          </p>
        </CardContent>
      </Card>
    </form>
  );
}
