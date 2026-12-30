import { useState } from "react";
import { ImeInput } from "./ime";
import type { GraphPerson } from "./relationship";

export function PersonPicker({ label, value, people, onValueChange, required }: {
  label: string; value: string; people: GraphPerson[]; onValueChange: (id: string) => void; required?: boolean;
}) {
  const [text, setText] = useState("");
  const query = text.trim().toLocaleLowerCase();
  const matches = query ? people.filter((person) => person.id === value ||
    `${person.name} ${person.current_title ?? ""}`.toLocaleLowerCase().includes(query)) : people;

  return <div className="path-person-field">
    <label>{label}<select required={required} value={value} onChange={(event) => onValueChange(event.target.value)}>
      <option value="">请选择</option>
      {matches.map((person) => <option key={person.id} value={person.id}>
        {person.name}{person.current_title && " · " + person.current_title}
      </option>)}
    </select></label>
    <details><summary>按姓名筛选</summary>
      <ImeInput type="search" aria-label={`筛选${label}`} value={text} onValueChange={setText} />
    </details>
  </div>;
}
