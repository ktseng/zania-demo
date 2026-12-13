const paths = {
  help: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M9 9a3 3 0 1 1 5 2.2c-1.5 1-2 1.4-2 2.8M12 17h.01',
  external: 'M6 18 18 6M6 6h12v12',
  file: 'M6 2h8l5 5v13a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2ZM13 2v6h6M8 12h7M8 16h5',
  messages: 'M19 14a2 2 0 0 1-2 2H9l-5 4V6a2 2 0 0 1 2-2h11a2 2 0 0 1 2 2zM8 8h7M8 12h4',
  book: 'M12 6C9 4 6 4 2 4v15c4 0 7 0 10 2 3-2 6-2 10-2V4c-4 0-7 0-10 2v15',
  example: 'M15 3h4l2 2v13h-3M6 6h7l3 3v12H4V6h2ZM8 12h4M8 16h3',
  arrow: 'M4 12h16m-7-7 7 7-7 7',
  retry: 'M3 11a9 9 0 1 1 2 7M3 4v7h7',
  code: 'M9 4C7 4 6 5 6 7v2c0 2-1 3-3 3 2 0 3 1 3 3v2c0 2 1 3 3 3M15 4c2 0 3 1 3 3v2c0 2 1 3 3 3-2 0-3 1-3 3v2c0 2-1 3-3 3',
  edit: 'm14 6 4 4M4 20l5-1L21 7q1-1 0-2l-2-2q-1-1-2 0L5 15z',
  close: 'm6 6 12 12M18 6 6 18',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4',
  down: 'm6 9 6 6 6-6',
  upload: 'M12 16V3m-5 5 5-5 5 5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4',
}

export default function Icon({ name, size = 18 }: { name: keyof typeof paths; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[name]} />
    </svg>
  )
}
