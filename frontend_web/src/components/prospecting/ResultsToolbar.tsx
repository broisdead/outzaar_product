import Segmented from '../ui/Segmented'

export type SortKey = 'fit' | 'name'

interface Props {
  sort: SortKey
  onSort: (s: SortKey) => void
}

export default function ResultsToolbar({ sort, onSort }: Props) {
  return (
    <div className="flex flex-wrap items-center justify-end gap-4">
      <Segmented<SortKey>
        id="prospect-sort"
        ariaLabel="Sort prospects"
        size="sm"
        value={sort}
        onChange={onSort}
        options={[
          { value: 'fit', label: 'Best fit' },
          { value: 'name', label: 'Name' },
        ]}
      />
    </div>
  )
}
